import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import * as api from "../src/api/recurring.js";
import { useLastSavedStore } from "../src/stores/lastSaved.js";
import { httpError, makePrefill, makeRule } from "./_recurringFixtures.js";

beforeEach(async () => {
  await allure.epic("Recurring");
  await allure.feature("Frontend");
  await allure.story("Last saved store");
});

const ENTRY = {
  client_expense_id: "client-5",
  amount: 3600,
  currency: "RSD",
  category_id: 2,
  category_name: "Internet",
  expense_datetime: "2026-12-08T10:00:00+01:00",
};

beforeEach(() => {
  localStorage.clear();
  setActivePinia(createPinia());
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("last saved store", () => {
  it("survives an app reload", () => {
    useLastSavedStore().record(ENTRY, { synced: false });
    setActivePinia(createPinia());
    expect(useLastSavedStore().expense).toMatchObject({
      client_expense_id: "client-5",
      date: "2026-12-08",
      synced: false,
    });
  });

  it("forgets the shown expense, and no other", () => {
    const store = useLastSavedStore();
    store.record(ENTRY, { synced: false });
    store.forget("client-6");
    expect(store.expense).not.toBeNull();
    store.forget("client-5");
    expect(store.expense).toBeNull();
    expect(localStorage.getItem("dinary:lastSaved:v1")).toBeNull();
  });

  it("ignores broken stored data", () => {
    localStorage.setItem("dinary:lastSaved:v1", "{oops");
    expect(useLastSavedStore().expense).toBeNull();
  });

  it.each([
    ["only an id", { client_expense_id: "x" }],
    ["no amount", { amount: undefined }],
    ["a text amount", { amount: "900" }],
    ["no currency", { currency: null }],
    ["a malformed date", { date: "Dec 8" }],
    ["no category name", { category_name: undefined }],
    ["a text category id", { category_id: "2" }],
    ["no sync state", { synced: undefined }],
    ["no rule state", { has_rule: "no" }],
  ])("drops a stored expense with %s", (_name, change) => {
    useLastSavedStore().record(ENTRY, { synced: true });
    const stored = JSON.parse(localStorage.getItem("dinary:lastSaved:v1"));
    const broken = change.client_expense_id ? change : { ...stored, ...change };
    localStorage.setItem("dinary:lastSaved:v1", JSON.stringify(broken));
    setActivePinia(createPinia());
    expect(useLastSavedStore().expense).toBeNull();
  });

  it("counts the expense as sent once it left the queue, and keeps it pending while queued", () => {
    const store = useLastSavedStore();
    store.record(ENTRY, { synced: false });
    store.settle([{ client_expense_id: "client-5" }, { client_expense_id: "other" }]);
    expect(store.expense.synced).toBe(false);
    store.settle([{ client_expense_id: "other" }]);
    expect(store.expense).toMatchObject({ synced: true, checked: false });
  });

  it("is not changed when another expense finishes syncing", () => {
    const store = useLastSavedStore();
    store.record(ENTRY, { synced: false });
    const shown = store.expense;
    store.markSynced("earlier");
    expect(store.expense).toBe(shown);
  });

  it("asks nothing while the expense is queued", async () => {
    const prefill = vi.spyOn(api, "fetchPrefill");
    const store = useLastSavedStore();
    store.record(ENTRY, { synced: false });
    await store.check();
    expect(prefill).not.toHaveBeenCalled();
  });

  it("learns about an existing reminder once, and again after a change", async () => {
    const prefill = vi
      .spyOn(api, "fetchPrefill")
      .mockResolvedValue(makePrefill({ existing_rule: makeRule() }));
    const store = useLastSavedStore();
    store.record(ENTRY, { synced: false });
    store.markSynced("client-5");
    await store.check();
    await store.check();
    expect(prefill).toHaveBeenCalledTimes(1);
    expect(prefill).toHaveBeenCalledWith({ client_expense_id: "client-5" });
    expect(store.expense.has_rule).toBe(true);
    store.requestCheck();
    await store.check();
    expect(prefill).toHaveBeenCalledTimes(2);
  });

  it("shows the expense as it was edited", async () => {
    const edited = { ...makePrefill().expense, amount: 4000, date: "2026-12-07", category_name: "Phone" };
    vi.spyOn(api, "fetchPrefill").mockResolvedValue(makePrefill({ expense: edited }));
    const store = useLastSavedStore();
    store.record(ENTRY, { synced: true });
    await store.check();
    expect(store.expense).toMatchObject({ amount: 4000, date: "2026-12-07", category_name: "Phone" });
  });

  it("disappears when the expense was deleted", async () => {
    vi.spyOn(api, "fetchPrefill").mockRejectedValue(httpError(404));
    const store = useLastSavedStore();
    store.record(ENTRY, { synced: true });
    await store.check();
    expect(store.expense).toBeNull();
    expect(localStorage.getItem("dinary:lastSaved:v1")).toBeNull();
  });

  it("offers no reminder for an expense that cannot start one", async () => {
    vi.spyOn(api, "fetchPrefill").mockRejectedValue(httpError(422));
    const store = useLastSavedStore();
    store.record(ENTRY, { synced: true });
    await store.check();
    expect(store.expense).toMatchObject({ eligible: false, checked: true });
  });

  it("keeps the expense when the check fails on the way", async () => {
    vi.spyOn(api, "fetchPrefill").mockRejectedValue(new Error("offline"));
    const store = useLastSavedStore();
    store.record(ENTRY, { synced: true });
    await store.check();
    expect(store.expense).toMatchObject({ client_expense_id: "client-5", checked: false });
  });

  it.each([
    ["an answer", () => Promise.resolve(makePrefill())],
    ["a 404", () => Promise.reject(httpError(404))],
  ])("ignores %s about an expense that is no longer shown", async (_name, answer) => {
    let release;
    const gate = new Promise((resolve) => {
      release = resolve;
    });
    vi.spyOn(api, "fetchPrefill").mockImplementation(() => gate.then(answer));
    const store = useLastSavedStore();
    store.record(ENTRY, { synced: true });
    const checking = store.check();
    store.record({ ...ENTRY, client_expense_id: "newer", amount: 1 }, { synced: false });
    release();
    await checking;
    expect(store.expense).toMatchObject({ client_expense_id: "newer", amount: 1 });
  });
});
