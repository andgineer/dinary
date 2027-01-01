import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { flushPromises } from "@vue/test-utils";
import { setActivePinia, createPinia } from "pinia";
import { useIncomeStore } from "../src/stores/income.js";
import * as incomeApi from "../src/api/income.js";
import { useToastStore } from "../src/stores/toast.js";
import { useAnalyticsStore } from "../src/stores/analytics.js";

beforeEach(async () => {
  await allure.epic("Income");
  await allure.feature("Frontend");
});

beforeEach(() => {
  localStorage.clear();
  setActivePinia(createPinia());
});

afterEach(() => {
  vi.restoreAllMocks();
});

const ITEM_A = { id: 1, year: 2026, month: 5, income_date: "2026-05-15", amount: 540, currency: "EUR", amount_original: 540, currency_original: "EUR", comment: null };
const ITEM_B = { id: 2, year: 2026, month: 4, income_date: "2026-04-10", amount: 400, currency: "EUR", amount_original: 400, currency_original: "EUR", comment: null };

describe("income store: loadNextPage()", () => {
  it("appends items and advances page", async () => {
    vi.spyOn(incomeApi, "listIncomes").mockResolvedValueOnce({ items: [ITEM_A], has_more: false });
    const store = useIncomeStore();
    await store.loadNextPage();
    expect(store.items).toEqual([ITEM_A]);
    expect(store.page).toBe(1);
    expect(store.hasMore).toBe(false);
  });

  it("deduplicates by id across pages", async () => {
    vi.spyOn(incomeApi, "listIncomes")
      .mockResolvedValueOnce({ items: [ITEM_A], has_more: true })
      .mockResolvedValueOnce({ items: [ITEM_A, ITEM_B], has_more: false });
    const store = useIncomeStore();
    await store.loadNextPage();
    await store.loadNextPage();
    expect(store.items).toHaveLength(2);
  });

  it("does not fetch when loading is already in progress", async () => {
    const spy = vi.spyOn(incomeApi, "listIncomes").mockResolvedValue({ items: [], has_more: false });
    const store = useIncomeStore();
    store.loading = true;
    await store.loadNextPage();
    expect(spy).not.toHaveBeenCalled();
  });
});

describe("income store: add()", () => {
  it("resets and reloads on success", async () => {
    vi.spyOn(incomeApi, "createIncome").mockResolvedValueOnce(ITEM_A);
    vi.spyOn(incomeApi, "listIncomes").mockResolvedValueOnce({ items: [ITEM_A], has_more: false });
    const store = useIncomeStore();
    store.items = [ITEM_B];
    store.page = 1;
    await store.add({ income_date: "2026-05-15", amount_original: 540, currency_original: "EUR" });
    await flushPromises();
    expect(store.items).toEqual([ITEM_A]);
    expect(store.page).toBe(1);
  });

  it("shows error toast and rethrows on failure", async () => {
    vi.spyOn(incomeApi, "createIncome").mockRejectedValueOnce(new Error("network error"));
    const store = useIncomeStore();
    const toast = useToastStore();
    await expect(store.add({})).rejects.toThrow();
    expect(toast.visible).toBe(true);
  });
});

describe("income store: add() that may have been stored", () => {
  it("has the list read again when the answer is lost", async () => {
    vi.spyOn(incomeApi, "createIncome").mockRejectedValueOnce(new Error("no answer"));
    const store = useIncomeStore();
    await expect(store.add({})).rejects.toThrow("no answer");
    expect(store.dirtyFlag).toBe(true);
  });

  it("leaves the list alone when the server refuses the income", async () => {
    vi.spyOn(incomeApi, "createIncome").mockRejectedValueOnce(Object.assign(new Error("no rate"), { status: 422 }));
    const store = useIncomeStore();
    await expect(store.add({})).rejects.toThrow("no rate");
    expect(store.dirtyFlag).toBe(false);
  });

  it("shows the income the server already has, and says so wherever the user is by then", async () => {
    const conflict = Object.assign(new Error("already saved"), { status: 409, detail: { income: ITEM_A } });
    vi.spyOn(incomeApi, "createIncome").mockRejectedValueOnce(conflict);
    vi.spyOn(incomeApi, "listIncomes").mockResolvedValueOnce({ items: [ITEM_A], has_more: false });
    const store = useIncomeStore();
    await expect(store.add({})).rejects.toBe(conflict);
    await flushPromises();
    expect(store.items).toEqual([ITEM_A]);
    expect(useToastStore().message).toBe("already saved");
    expect(useAnalyticsStore().dirtyFlag).toBe(true);
  });
});

describe("income store: patch()", () => {
  it("resets and reloads on success", async () => {
    vi.spyOn(incomeApi, "updateIncome").mockResolvedValueOnce({ ...ITEM_A, amount: 600 });
    vi.spyOn(incomeApi, "listIncomes").mockResolvedValueOnce({ items: [{ ...ITEM_A, amount: 600 }], has_more: false });
    const store = useIncomeStore();
    await store.patch(1, { amount_original: 600, currency_original: "EUR" });
    await flushPromises();
    expect(store.items[0].amount).toBe(600);
  });
});

describe("income store: remove()", () => {
  it("resets and reloads on success", async () => {
    vi.spyOn(incomeApi, "deleteIncome").mockResolvedValueOnce(undefined);
    vi.spyOn(incomeApi, "listIncomes").mockResolvedValueOnce({ items: [], has_more: false });
    const store = useIncomeStore();
    store.items = [ITEM_A];
    await store.remove(1);
    await flushPromises();
    expect(store.items).toEqual([]);
  });
});

describe("income store: analytics dirty flag", () => {
  it.each([
    ["add", "createIncome", (store) => store.add({ income_date: "2026-05-15", amount_original: 540, currency_original: "EUR" })],
    ["patch", "updateIncome", (store) => store.patch(1, { amount_original: 600, currency_original: "EUR" })],
    ["remove", "deleteIncome", (store) => store.remove(1)],
  ])("%s marks analytics dirty on success", async (_name, apiFn, action) => {
    vi.spyOn(incomeApi, apiFn).mockResolvedValueOnce(ITEM_A);
    vi.spyOn(incomeApi, "listIncomes").mockResolvedValueOnce({ items: [], has_more: false });
    await action(useIncomeStore());
    expect(useAnalyticsStore().dirtyFlag).toBe(true);
  });

  it("leaves analytics clean when the save fails", async () => {
    vi.spyOn(incomeApi, "createIncome").mockRejectedValueOnce(new Error("network error"));
    await expect(useIncomeStore().add({})).rejects.toThrow();
    expect(useAnalyticsStore().dirtyFlag).toBe(false);
  });
});

describe("income store: reset()", () => {
  it("clears items, page, and hasMore", () => {
    const store = useIncomeStore();
    store.items = [ITEM_A];
    store.page = 3;
    store.hasMore = false;
    store.reset();
    expect(store.items).toEqual([]);
    expect(store.page).toBe(0);
    expect(store.hasMore).toBe(true);
  });
});

describe("income store: answers that arrive after a reset", () => {
  function deferredList() {
    const calls = [];
    vi.spyOn(incomeApi, "listIncomes").mockImplementation(
      () => new Promise((resolve, reject) => calls.push({ resolve, reject })),
    );
    return calls;
  }

  it.each([["old first", [0, 1]], ["new first", [1, 0]]])("keeps only the new list with the %s", async (_name, order) => {
    const calls = deferredList();
    const store = useIncomeStore();
    const old = store.loadNextPage();
    store.reset();
    const fresh = store.loadNextPage();
    for (const i of order) {
      calls[i].resolve(i === 0 ? { items: [ITEM_B], has_more: true } : { items: [ITEM_A], has_more: false });
      await flushPromises();
    }
    await Promise.all([old, fresh]);

    expect(store.items).toEqual([ITEM_A]);
    expect(store.page).toBe(1);
    expect(store.hasMore).toBe(false);
  });

  it("ignores an old failure while the new page is still loading", async () => {
    const calls = deferredList();
    const store = useIncomeStore();
    const old = store.loadNextPage();
    store.reset();
    const fresh = store.loadNextPage();
    calls[0].reject(new Error("late"));
    await old;
    expect(useToastStore().visible).toBe(false);
    expect(store.loading).toBe(true);

    calls[1].resolve({ items: [ITEM_A], has_more: false });
    await fresh;
    expect(store.items).toEqual([ITEM_A]);
  });
});

describe("income store: lists after a write", () => {
  function pagedServer(rows) {
    return vi.spyOn(incomeApi, "listIncomes").mockImplementation(async ({ page, pageSize }) => ({
      items: rows.slice((page - 1) * pageSize, page * pageSize),
      has_more: page * pageSize < rows.length,
    }));
  }

  it("shows every remaining income after one of 21 is deleted", async () => {
    const rows = Array.from({ length: 21 }, (_, i) => ({ ...ITEM_A, id: i + 1 }));
    pagedServer(rows);
    vi.spyOn(incomeApi, "deleteIncome").mockImplementation(async () => { rows.shift(); });
    const store = useIncomeStore();
    await store.loadNextPage();

    await store.remove(1);
    await flushPromises();
    await store.loadNextPage();

    expect(store.items.map((i) => i.id)).toEqual(rows.map((i) => i.id));
  });

  it("loads nothing after a deletion from a fully loaded list", async () => {
    const list = pagedServer([ITEM_A, ITEM_B]);
    vi.spyOn(incomeApi, "deleteIncome").mockResolvedValue(null);
    const store = useIncomeStore();
    await store.loadNextPage();

    await store.remove(ITEM_A.id);
    await flushPromises();

    expect(store.items).toEqual([ITEM_B]);
    expect(list).toHaveBeenCalledTimes(1);
  });

  it("reports a saved edit as saved and the list as stale when the reload fails", async () => {
    const list = pagedServer([ITEM_A]);
    vi.spyOn(incomeApi, "updateIncome").mockResolvedValue(null);
    const store = useIncomeStore();
    await store.loadNextPage();
    list.mockRejectedValueOnce(new Error("offline"));

    await store.patch(1, { amount_original: 600 });
    await flushPromises();

    expect(useToastStore().type).toBe("info");
    expect(useToastStore().message).toContain("saved");
    expect(store.items).toEqual([ITEM_A]);
    expect(store.dirtyFlag).toBe(true);

    await store.loadIfNeeded();
    expect(list).toHaveBeenCalledTimes(3);
    expect(store.dirtyFlag).toBe(false);
  });
});
