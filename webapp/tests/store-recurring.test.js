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
  makePaymentRule,
  makeRule,
  makeScreen,
  makeSupply,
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

  it("shows the narrowed range of the reminder a separate one was split from", async () => {
    const store = await loaded([makePaymentRule({ amount_low: 987 })]);
    const narrowed = makePaymentRule({ amount_low: 1217 });
    const post = vi
      .spyOn(api, "postRule")
      .mockResolvedValue({ status: "ok", rule: makeRule({ id: 2 }), adjusted: [narrowed] });
    await store.createRule({ ...ids, separate: true }, body);
    expect(post).toHaveBeenCalledWith({ ...ids, separate: true, ...body });
    expect(store.rules).toEqual([narrowed, makeRule({ id: 2 })]);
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

describe("recurring store: missed payments", () => {
  it.each([
    ["flags a missed payment rule", { rules: [makePaymentRule()] }, true],
    ["ignores a rule that is only due", { rules: [makePaymentRule({ status: "due" })] }, false],
    ["ignores a rule that needs a review", { rules: [makePaymentRule({ status: "review" })] }, false],
    ["ignores a cycle marked as paid", { rules: [makePaymentRule({ status: "settled" })] }, false],
    ["ignores a due supply", { rules: [makeRule({ status: "due" })] }, false],
    [
      "ignores a learned payment",
      { worth_checking: [makePayment({ expectations: [makeExpectation({ status: "missing" })] })] },
      false,
    ],
  ])("%s", async (_name, overrides, flagged) => {
    mockScreen(overrides);
    const store = useRecurringStore();
    await store.load();
    expect(store.hasMissedPayment).toBe(flagged);
  });

  it("has nothing to flag before the first copy", () => {
    expect(useRecurringStore().hasMissedPayment).toBe(false);
  });
});

describe("recurring store: a cycle marked as paid", () => {
  const missed = makePaymentRule();
  // The server answers a change before it has worked out the new state.
  const waiting = makePaymentRule({ status: null, cycle_date: null, next_date: null, last: null });

  async function loaded() {
    mockScreen({ rules: [missed] });
    const store = useRecurringStore();
    await store.load();
    return store;
  }

  it("settles the cycle at once and asks for new lists", async () => {
    const store = await loaded();
    const recheck = vi.spyOn(useLastSavedStore(), "requestCheck");
    vi.spyOn(api, "settleCycle").mockResolvedValue({ rule: waiting });
    await store.settleCycle(1, "2026-12-08");
    expect(api.settleCycle).toHaveBeenCalledWith(1, "2026-12-08");
    const [rule] = store.rules;
    expect([rule.status, rule.cycle_date, rule.last]).toEqual(["settled", "2026-12-08", missed.last]);
    expect(store.hasMissedPayment).toBe(false);
    expect(store.dirtyFlag).toBe(true);
    expect(recheck).toHaveBeenCalled();
    setActivePinia(createPinia());
    expect(useRecurringStore().rules[0].status).toBe("settled");
  });

  it("undoes the mark and flags the payment again", async () => {
    const store = await loaded();
    vi.spyOn(api, "settleCycle").mockResolvedValue({ rule: waiting });
    vi.spyOn(api, "unsettleCycle").mockResolvedValue({ rule: waiting });
    await store.settleCycle(1, "2026-12-08");
    await store.unsettleCycle(1, "2026-12-08");
    expect(api.unsettleCycle).toHaveBeenCalledWith(1, "2026-12-08");
    expect(store.hasMissedPayment).toBe(true);
  });

  it("keeps the mark while the server is refreshing, then trusts the server", async () => {
    const store = await loaded();
    vi.spyOn(api, "settleCycle").mockResolvedValue({ rule: waiting });
    await store.settleCycle(1, "2026-12-08");
    mockScreen({ rules: [waiting], refresh_pending: true });
    await store.load();
    expect(store.rules[0].status).toBe("settled");
    mockScreen({ rules: [missed] });
    await store.load();
    expect(store.hasMissedPayment).toBe(true);
  });

  it("leaves a later cycle alone", async () => {
    const store = await loaded();
    vi.spyOn(api, "settleCycle").mockResolvedValue({ rule: missed });
    await store.settleCycle(1, "2026-11-08");
    expect(store.hasMissedPayment).toBe(true);
  });

  it("keeps the payment flagged when saving fails, and still asks for new lists", async () => {
    const store = await loaded();
    vi.spyOn(api, "settleCycle").mockRejectedValue(new Error("down"));
    await expect(store.settleCycle(1, "2026-12-08")).rejects.toThrow("down");
    expect(store.hasMissedPayment).toBe(true);
    expect(store.dirtyFlag).toBe(true);
  });

  it("drops a rule that was deleted elsewhere", async () => {
    const store = await loaded();
    vi.spyOn(api, "settleCycle").mockRejectedValue(httpError(404, "Rule not found"));
    await expect(store.settleCycle(1, "2026-12-08")).rejects.toThrow("Rule not found");
    expect(store.rules).toEqual([]);
  });
});

describe("recurring store: hidden products", () => {
  const bag = { id: 7, label: "bag", category_name: "Household" };

  async function loaded(overrides) {
    mockScreen(overrides);
    const store = useRecurringStore();
    await store.load();
    return store;
  }

  it("takes the suggestion off every list and keeps the rest", async () => {
    const other = makeExpectation({ suggestion_id: "calendar-6" });
    const store = await loaded({
      payments: [makePayment({ expectations: [makeExpectation(), other] })],
      worth_checking: [makePayment({ id: "bags" })],
      next_shopping: [makeSupply({ suggestion_id: "calendar-5" }), makeSupply()],
    });
    vi.spyOn(api, "hideProduct").mockResolvedValue({ hidden: bag });
    await store.hideProduct("calendar-5");
    expect(store.screen.payments[0].expectations).toEqual([other]);
    expect(store.screen.worth_checking).toEqual([]);
    expect(store.screen.next_shopping).toEqual([makeSupply()]);
    expect(store.hidden).toEqual([bag]);
    expect(store.dirtyFlag).toBe(true);
  });

  it("changes nothing when hiding fails", async () => {
    const store = await loaded({ next_shopping: [makeSupply()] });
    vi.spyOn(api, "hideProduct").mockRejectedValue(httpError(500));
    await expect(store.hideProduct("interval-52")).rejects.toThrow();
    expect(store.screen.next_shopping).toHaveLength(1);
  });

  it.each([
    ["shows it again", () => Promise.resolve(null)],
    ["treats an unknown one as shown", () => Promise.reject(httpError(404))],
  ])("%s", async (_name, answer) => {
    const store = await loaded({ hidden: [bag] });
    vi.spyOn(api, "showProduct").mockImplementation(answer);
    await store.showProduct(7);
    expect(store.hidden).toEqual([]);
    expect(store.dirtyFlag).toBe(true);
  });
});

describe("recurring store: unusable data", () => {
  it("ignores a cache it cannot show and fetches again", async () => {
    localStorage.setItem("dinary:recurring:v3", JSON.stringify({ version: "old" }));
    localStorage.setItem("dinary:recurring:fetchedAt", String(Date.now()));
    const fetch = mockScreen();
    const store = useRecurringStore();
    expect(store.screen).toBeNull();
    await store.loadIfNeeded();
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("fetches again instead of showing today's copy from the previous app version", async () => {
    localStorage.setItem("dinary:recurring:v2", JSON.stringify(makeScreen({ rules: [makeRule()] })));
    localStorage.setItem("dinary:recurring:fetchedAt", String(Date.now()));
    const fetch = mockScreen();
    const store = useRecurringStore();
    expect(store.screen).toBeNull();
    expect(localStorage.getItem("dinary:recurring:v2")).toBeNull();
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
