import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import * as api from "../src/api/recurring.js";
import { useLastSavedStore } from "../src/stores/lastSaved.js";
import { useRecurringStore } from "../src/stores/recurring.js";
import {
  EMPTY_QUEUE,
  httpError,
  makeExpectation,
  makePayment,
  makeRule,
  makeScreen,
} from "./_recurringFixtures.js";

beforeEach(async () => {
  await allure.epic("Recurring");
  await allure.feature("Frontend");
  await allure.story("Recurring store");
});

beforeEach(() => {
  localStorage.clear();
  setActivePinia(createPinia());
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

function mockScreen(overrides) {
  return vi.spyOn(api, "fetchRecurring").mockResolvedValue(makeScreen(overrides));
}

describe("recurring store: freshness", () => {
  it("keeps the screen across a reload and does not refetch it", async () => {
    const fetch = mockScreen({ rules: [makeRule()] });
    await useRecurringStore().loadIfNeeded();
    setActivePinia(createPinia());
    const store = useRecurringStore();
    expect(store.rules).toHaveLength(1);
    await store.loadIfNeeded();
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["a refresh is pending", { refresh_pending: true }],
    ["the lists are not for today", { stale: true }],
    ["a receipt is pending", { receipts_queue: { ...EMPTY_QUEUE, pending: 1 } }],
    ["a receipt is in progress", { receipts_queue: { ...EMPTY_QUEUE, in_progress: 1 } }],
    ["a receipt is sleeping", { receipts_queue: { ...EMPTY_QUEUE, sleeping: 1 } }],
  ])("stays dirty while %s", async (_name, overrides) => {
    mockScreen(overrides);
    const store = useRecurringStore();
    await store.load();
    expect(store.isStale()).toBe(true);
  });

  it("is fresh when only failed receipts remain", async () => {
    mockScreen({ receipts_queue: { ...EMPTY_QUEUE, poisoned: 1 } });
    const store = useRecurringStore();
    await store.load();
    expect(store.isStale()).toBe(false);
  });

  it("goes stale at midnight, before the 24 hours are over", async () => {
    vi.useFakeTimers({ now: new Date(2026, 11, 15, 23, 50) });
    mockScreen();
    const store = useRecurringStore();
    await store.load();
    expect(store.isStale()).toBe(false);
    vi.setSystemTime(new Date(2026, 11, 16, 0, 10));
    expect(store.isStale()).toBe(true);
  });

  it("survives a mark made while the request was under way", async () => {
    mockScreen();
    const store = useRecurringStore();
    const loading = store.load();
    store.markDirty();
    await loading;
    expect(store.dirtyFlag).toBe(true);
  });

  it("shares one request between callers", async () => {
    const fetch = mockScreen();
    const store = useRecurringStore();
    await Promise.all([store.load(), store.load(), store.loadIfNeeded()]);
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("keeps the old screen and stays dirty when a request fails", async () => {
    mockScreen({ rules: [makeRule()] });
    const store = useRecurringStore();
    await store.load();
    store.markDirty();
    api.fetchRecurring.mockRejectedValue(new Error("down"));
    await expect(store.loadIfNeeded()).rejects.toThrow("down");
    expect(store.rules).toHaveLength(1);
    expect(store.dirtyFlag).toBe(true);
    expect(store.loading).toBe(false);
  });
});

describe("recurring store: rules", () => {
  const ids = { client_rule_id: "rule-uuid", expense_id: 5 };
  const body = { kind: "interval", label: "Coffee", interval_days: 10 };

  async function loaded(rules = []) {
    mockScreen({ rules });
    const store = useRecurringStore();
    await store.load();
    return store;
  }

  it("adds a created rule at once and asks for new lists", async () => {
    const store = await loaded();
    const recheck = vi.spyOn(useLastSavedStore(), "requestCheck");
    const post = vi.spyOn(api, "postRule").mockResolvedValue({ status: "ok", rule: makeRule() });
    await store.createRule(ids, body);
    expect(post).toHaveBeenCalledWith({ ...ids, ...body });
    expect(store.rules.map((rule) => rule.id)).toEqual([1]);
    expect(store.dirtyFlag).toBe(true);
    expect(recheck).toHaveBeenCalled();
  });

  it("applies an edited form when an earlier attempt had already been stored", async () => {
    const store = await loaded();
    vi.spyOn(api, "postRule").mockRejectedValue(httpError(409));
    api.fetchRecurring.mockResolvedValue(makeScreen({ rules: [makeRule({ id: 8 })] }));
    const put = vi.spyOn(api, "putRule").mockResolvedValue({ rule: makeRule({ id: 8, label: "Tea" }) });
    await store.createRule(ids, { ...body, label: "Tea" });
    expect(put).toHaveBeenCalledWith(8, { ...body, label: "Tea" });
    expect(store.rules.map((rule) => rule.label)).toEqual(["Tea"]);
  });

  it("creates the rule under a fresh id when the stored one was deleted elsewhere", async () => {
    const store = await loaded();
    const post = vi
      .spyOn(api, "postRule")
      .mockRejectedValueOnce(httpError(409, "client_rule_id already exists"))
      .mockResolvedValueOnce({ status: "ok", rule: makeRule({ id: 9 }) });
    await store.createRule(ids, body, () => "fresh-id");
    expect(post.mock.calls.map(([sent]) => sent.client_rule_id)).toEqual([ids.client_rule_id, "fresh-id"]);
    expect(post).toHaveBeenLastCalledWith({ ...ids, client_rule_id: "fresh-id", ...body });
    expect(store.rules.map((rule) => rule.id)).toEqual([9]);
  });

  it("hands over the reminder the expense already has", async () => {
    const store = await loaded();
    const owner = httpError(409, "This expense already has a reminder");
    owner.detail = { message: "This expense already has a reminder", rule_id: 6 };
    const post = vi.spyOn(api, "postRule").mockRejectedValue(owner);
    api.fetchRecurring.mockResolvedValue(makeScreen({ rules: [makeRule({ id: 6 })] }));
    const put = vi.spyOn(api, "putRule");
    await expect(store.createRule(ids, body)).rejects.toMatchObject({
      message: "This expense already has a reminder",
      existingRule: makeRule({ id: 6 }),
    });
    expect(post).toHaveBeenCalledTimes(1);
    expect(put).not.toHaveBeenCalled();
    expect(store.rules.map((rule) => rule.id)).toEqual([6]);
  });

  it("tries a fresh id once and then says plainly that saving failed", async () => {
    const store = await loaded();
    const post = vi.spyOn(api, "postRule").mockRejectedValue(httpError(409, "client_rule_id already exists"));
    await expect(store.createRule(ids, body, () => "fresh-id")).rejects.toThrow(
      "Couldn't save the reminder. Try again.",
    );
    expect(post).toHaveBeenCalledTimes(2);
  });

  it("marks the lists dirty even when the answer was lost", async () => {
    const store = await loaded();
    vi.spyOn(api, "postRule").mockRejectedValue(new TypeError("network"));
    await expect(store.createRule(ids, body)).rejects.toThrow("network");
    expect(store.dirtyFlag).toBe(true);
  });

  it.each([
    ["updateRule", "putRule", [1, body], { label: "Tea" }],
    ["pauseRule", "pauseRule", [1], { paused: true }],
    ["resumeRule", "resumeRule", [1], { paused: false }],
  ])("%s replaces the rule", async (action, endpoint, args, change) => {
    const store = await loaded([makeRule()]);
    const request = vi.spyOn(api, endpoint).mockResolvedValue({ rule: makeRule(change) });
    await store[action](...args);
    expect(request).toHaveBeenCalledWith(...args);
    expect(store.rules).toEqual([makeRule(change)]);
    expect(store.dirtyFlag).toBe(true);
  });

  it("drops a rule that was deleted elsewhere", async () => {
    const store = await loaded([makeRule()]);
    vi.spyOn(api, "putRule").mockRejectedValue(httpError(404, "Rule not found"));
    await expect(store.updateRule(1, body)).rejects.toThrow("Rule not found");
    expect(store.rules).toEqual([]);
  });

  it.each([
    ["deletes a rule", () => Promise.resolve(null)],
    ["treats an unknown rule as deleted", () => Promise.reject(httpError(404))],
  ])("%s", async (_name, answer) => {
    const store = await loaded([makeRule()]);
    vi.spyOn(api, "deleteRule").mockImplementation(answer);
    await store.deleteRule(1);
    expect(store.rules).toEqual([]);
  });

  it("keeps a rule whose deletion failed", async () => {
    const store = await loaded([makeRule()]);
    vi.spyOn(api, "deleteRule").mockRejectedValue(new Error("down"));
    await expect(store.deleteRule(1)).rejects.toThrow("down");
    expect(store.rules).toHaveLength(1);
  });
});

const missedRule = (overrides = {}) =>
  makeExpectation({
    suggestion_id: null,
    rule_id: 1,
    status: "missing",
    entry: null,
    ...overrides,
  });

function missedRow(expectation = missedRule()) {
  return makePayment({
    status: expectation.status,
    discrepancy: "worth_checking",
    current: { count: 0, totals: [] },
    entries: [],
    expectations: [expectation],
  });
}

describe("recurring store: missed payments", () => {
  async function loaded(overrides) {
    mockScreen(overrides);
    const store = useRecurringStore();
    await store.load();
    return store;
  }

  it("flags a missed payment of a reminder the user made", async () => {
    const store = await loaded({ worth_checking: [missedRow()] });
    expect(store.hasMissedPayment).toBe(true);
  });

  it("flags one in My payments too", async () => {
    const row = makePayment({ expectations: [makeExpectation(), missedRule({ due_date: "2026-12-09" })] });
    const store = await loaded({ payments: [row] });
    expect(store.hasMissedPayment).toBe(true);
  });

  it.each([
    ["a learned payment", missedRule({ suggestion_id: "calendar-5", rule_id: null })],
    ["a reminder that is only due", missedRule({ status: "due" })],
    ["a reminder that needs a review", missedRule({ status: "review" })],
    ["a cycle marked as paid", missedRule({ status: "settled" })],
  ])("does not flag %s", async (_name, expectation) => {
    const store = await loaded({ worth_checking: [missedRow(expectation)] });
    expect(store.hasMissedPayment).toBe(false);
  });

  it("does not flag a due supply reminder", async () => {
    const supply = { suggestion_id: null, rule_id: 2, kind: "supply", label: "Milk", due_date: "2026-12-01" };
    const store = await loaded({ next_shopping: [supply], rules: [makeRule({ id: 2, status: "due" })] });
    expect(store.hasMissedPayment).toBe(false);
  });

  it("has nothing to flag before the first copy", () => {
    expect(useRecurringStore().hasMissedPayment).toBe(false);
  });
});

describe("recurring store: a cycle marked as paid", () => {
  const rule = makeRule({ kind: "calendar", day_of_month: 8, interval_days: null });

  async function loaded() {
    mockScreen({ worth_checking: [missedRow()], rules: [rule] });
    const store = useRecurringStore();
    await store.load();
    return store;
  }

  it("settles the cycle at once and asks for new lists", async () => {
    const store = await loaded();
    const recheck = vi.spyOn(useLastSavedStore(), "requestCheck");
    const changed = { ...rule, status: null };
    const settle = vi.spyOn(api, "settleCycle").mockResolvedValue({ rule: changed });
    await store.settleCycle(1, "2026-12-08");
    expect(settle).toHaveBeenCalledWith(1, "2026-12-08");
    expect(store.screen.worth_checking).toEqual([]);
    const [row] = store.screen.payments;
    expect([row.status, row.discrepancy, row.expectations[0].status]).toEqual(["settled", "none", "settled"]);
    expect(store.hasMissedPayment).toBe(false);
    expect(store.rules).toEqual([changed]);
    expect(store.dirtyFlag).toBe(true);
    expect(recheck).toHaveBeenCalled();
    setActivePinia(createPinia());
    expect(useRecurringStore().screen.payments[0].status).toBe("settled");
  });

  it("undoes the mark and flags the payment again", async () => {
    const store = await loaded();
    vi.spyOn(api, "settleCycle").mockResolvedValue({ rule });
    const unsettle = vi.spyOn(api, "unsettleCycle").mockResolvedValue({ rule });
    await store.settleCycle(1, "2026-12-08");
    await store.unsettleCycle(1, "2026-12-08");
    expect(unsettle).toHaveBeenCalledWith(1, "2026-12-08");
    expect(store.screen.payments).toEqual([]);
    expect(store.screen.worth_checking[0].discrepancy).toBe("worth_checking");
    expect(store.hasMissedPayment).toBe(true);
  });

  it("leaves other cycles and reminders alone", async () => {
    const store = await loaded();
    vi.spyOn(api, "settleCycle").mockResolvedValue({ rule });
    await store.settleCycle(1, "2026-11-08");
    await store.settleCycle(3, "2026-12-08");
    expect(store.hasMissedPayment).toBe(true);
  });

  it("keeps the mark over lists the server has not refreshed yet, then trusts the server", async () => {
    const store = await loaded();
    vi.spyOn(api, "settleCycle").mockResolvedValue({ rule });
    await store.settleCycle(1, "2026-12-08");
    mockScreen({ worth_checking: [missedRow()], rules: [rule], refresh_pending: true });
    await store.load();
    expect(store.hasMissedPayment).toBe(false);
    mockScreen({ worth_checking: [missedRow()], rules: [rule] });
    await store.load();
    expect(store.hasMissedPayment).toBe(true);
  });

  it("keeps the payment flagged when saving fails, and still asks for new lists", async () => {
    const store = await loaded();
    vi.spyOn(api, "settleCycle").mockRejectedValue(new Error("down"));
    await expect(store.settleCycle(1, "2026-12-08")).rejects.toThrow("down");
    expect(store.hasMissedPayment).toBe(true);
    expect(store.dirtyFlag).toBe(true);
  });

  it("drops a reminder that was deleted elsewhere", async () => {
    const store = await loaded();
    vi.spyOn(api, "settleCycle").mockRejectedValue(httpError(404, "Rule not found"));
    await expect(store.settleCycle(1, "2026-12-08")).rejects.toThrow("Rule not found");
    expect(store.rules).toEqual([]);
  });
});

describe("recurring store: unusable data", () => {
  it("ignores a cache it cannot show and fetches again", async () => {
    localStorage.setItem("dinary:recurring:v1", JSON.stringify({ version: "old" }));
    localStorage.setItem("dinary:recurring:fetchedAt", String(Date.now()));
    const fetch = mockScreen();
    const store = useRecurringStore();
    expect(store.screen).toBeNull();
    await store.loadIfNeeded();
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("rejects an answer it cannot show and keeps what it had", async () => {
    mockScreen({ rules: [makeRule()] });
    const store = useRecurringStore();
    await store.load();
    api.fetchRecurring.mockResolvedValue({ detail: "Not Found" });
    await expect(store.load()).rejects.toThrow("Unexpected answer");
    expect(store.rules).toHaveLength(1);
  });
});
