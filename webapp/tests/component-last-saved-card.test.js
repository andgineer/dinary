import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import * as currenciesApi from "../src/api/currencies.js";
import * as catalogApi from "../src/api/catalog.js";
import * as expensesApi from "../src/api/expenses.js";
import * as api from "../src/api/recurring.js";
import { _resetForTest as resetFlush, flushQueue } from "../src/composables/flushQueue.js";
import { formatDay, localIsoDay } from "../src/composables/recurringFormat.js";
import { useCatalogStore } from "../src/stores/catalog.js";
import { useLastSavedStore } from "../src/stores/lastSaved.js";
import { _resetForTest as resetQueueStore, useQueueStore } from "../src/stores/queue.js";
import { useToastStore } from "../src/stores/toast.js";
import AddView from "../src/views/AddView.vue";
import { httpError, makePrefill, makeRule, makeScreen, plainText } from "./_recurringFixtures.js";

beforeEach(async () => {
  await allure.epic("Recurring");
  await allure.feature("Frontend");
  await allure.story("Last saved card");
});

const SNAPSHOT = {
  catalog_version: 1,
  category_groups: [{ id: 1, name: "Home", is_active: true }],
  categories: [
    { id: 10, group_id: 1, name: "Internet", is_active: true },
    { id: 11, group_id: 1, name: "Mobile", is_active: true },
  ],
  events: [],
  tags: [],
};

let pinia;
let wrapper;
let online;
let recorded;
let ruled;

async function deleteQueueDb() {
  await resetQueueStore();
  await new Promise((resolve) => {
    const request = indexedDB.deleteDatabase("dinary-v2");
    request.onsuccess = request.onerror = request.onblocked = resolve;
  });
}

// Plays the server: an expense is known only once it was posted.
function mockServer() {
  recorded = new Map();
  ruled = new Set();
  vi.spyOn(expensesApi, "postExpense").mockImplementation(async (expense) => {
    recorded.set(expense.client_expense_id, expense);
    return { status: "ok" };
  });
  vi.spyOn(api, "fetchPrefill").mockImplementation(async ({ client_expense_id }) => {
    const known = recorded.get(client_expense_id);
    if (!known) throw httpError(404, "Expense not found");
    const prefill = makePrefill({
      existing_rule: ruled.has(client_expense_id) ? makeRule() : null,
    });
    Object.assign(prefill.expense, {
      id: [...recorded.keys()].indexOf(client_expense_id) + 1,
      client_expense_id,
      date: known.expense_datetime.slice(0, 10),
      amount: known.amount,
      currency: known.currency,
      category_id: known.category_id,
    });
    return prefill;
  });
  vi.spyOn(api, "postRule").mockImplementation(async ({ expense_id }) => {
    ruled.add([...recorded.keys()][expense_id - 1]);
    return { status: "ok", rule: makeRule() };
  });
  vi.spyOn(api, "fetchRecurring").mockResolvedValue(makeScreen());
  vi.spyOn(expensesApi, "fetchCommentVocabulary").mockResolvedValue({
    as_of: "2026-06-01",
    half_life_days: 90,
    comments: [],
  });
}

beforeEach(async () => {
  localStorage.clear();
  pinia = createPinia();
  setActivePinia(pinia);
  resetFlush();
  await deleteQueueDb();
  online = true;
  vi.spyOn(navigator, "onLine", "get").mockImplementation(() => online);
  vi.spyOn(currenciesApi, "fetchCurrencies").mockResolvedValue({ codes: ["RSD", "EUR"], default_code: "RSD" });
  vi.spyOn(catalogApi, "fetchCatalog").mockResolvedValue(SNAPSHOT);
  mockServer();
  useCatalogStore().replaceSnapshot(SNAPSHOT);
  useCatalogStore().applyExpenseDefaults({ default_group_id: 1, default_category_ids: { 1: 10 } });
});

afterEach(async () => {
  wrapper.unmount();
  vi.restoreAllMocks();
  await deleteQueueDb();
});

async function openAdd() {
  wrapper = mount(AddView, {
    global: {
      plugins: [pinia],
      stubs: { Teleport: { template: "<div><slot /></div>" }, QrScanner: true, CategorySheet: true },
    },
  });
  await settle();
}

// fake-indexeddb needs several turns of the event loop for one transaction.
async function settle() {
  for (let i = 0; i < 15; i++) await flushPromises();
}

const find = (id) => wrapper.find(`[data-testid="${id}"]`);
const card = () => plainText(find("last-saved"));
const DAY = localIsoDay();

async function saveExpense(amount, { date = DAY } = {}) {
  await wrapper.find("[data-testid='amount-input']").setValue(String(amount));
  await wrapper.find("#date").setValue(date);
  await find("save-btn").trigger("click");
  // The form resets and sends the queue 800 ms after a save.
  await vi.waitFor(
    () => {
      if (wrapper.find("[data-testid='amount-input']").element.value !== "") throw new Error("not reset yet");
    },
    { timeout: 2_000 },
  );
  await settle();
}

describe("Last saved card", () => {
  it("is absent until something was saved and then sits below the form, above the buttons", async () => {
    await openAdd();
    expect(find("last-saved").exists()).toBe(false);
    await saveExpense(900);
    expect(card()).toBe("Last saved Internet 900 RSD Today Make recurring");
    const html = wrapper.html();
    expect(html.indexOf("last-saved")).toBeGreaterThan(html.indexOf("expense-form"));
    expect(html.indexOf("last-saved")).toBeLessThan(html.indexOf("qr-btn"));
  });

  it("stays after the toast and while the next expense is typed", async () => {
    await openAdd();
    await saveExpense(900);
    useToastStore().hide();
    await wrapper.find("[data-testid='amount-input']").setValue("55");
    expect(card()).toContain("900 RSD");
  });

  it("is replaced by the next save, even a backdated one", async () => {
    await openAdd();
    await saveExpense(900);
    await saveExpense(120, { date: "2026-03-04" });
    expect(card()).toContain(`120 RSD ${formatDay("2026-03-04")}`);
    expect(card()).not.toContain("Today");
  });

  it("stays when a save fails or the entry is invalid", async () => {
    await openAdd();
    await saveExpense(900);
    await wrapper.find("[data-testid='amount-input']").setValue("0");
    await find("save-btn").trigger("click");
    expect(card()).toContain("900 RSD");
    vi.spyOn(useQueueStore(), "enqueue").mockRejectedValue(new Error("disk full"));
    await wrapper.find("[data-testid='amount-input']").setValue("77");
    await find("save-btn").trigger("click");
    await settle();
    expect(useToastStore().message).toContain("disk full");
    expect(card()).toContain("900 RSD");
  });

  it("makes the shown expense recurring and then offers to edit the reminder", async () => {
    await openAdd();
    await saveExpense(100);
    await saveExpense(900);
    await wrapper.find("[data-testid='amount-input']").setValue("55");
    await wrapper.find("#comment").setValue("draft");

    await find("last-saved-action").trigger("click");
    await settle();
    expect(plainText(find("rule-source"))).toContain("900 RSD");
    await find("rule-save").trigger("click");
    await settle();

    expect(api.postRule).toHaveBeenCalledTimes(1);
    expect(api.postRule.mock.calls[0][0].expense_id).toBe(2);
    expect(find("rule-sheet").exists()).toBe(false);
    expect(find("last-saved-action").text()).toBe("Edit reminder");
    expect(wrapper.find("[data-testid='amount-input']").element.value).toBe("55");
    expect(wrapper.find("#comment").element.value).toBe("draft");
  });

  it("keeps the draft when the sheet is closed without saving", async () => {
    await openAdd();
    await saveExpense(900);
    await wrapper.find("[data-testid='amount-input']").setValue("55");
    await find("last-saved-action").trigger("click");
    await settle();
    await wrapper.find(".sheet-close").trigger("click");
    expect(find("rule-sheet").exists()).toBe(false);
    expect(wrapper.find("[data-testid='amount-input']").element.value).toBe("55");
    expect(api.postRule).not.toHaveBeenCalled();
  });

  it("waits for the shown expense, not for an earlier one", async () => {
    online = false;
    await openAdd();
    await saveExpense(100);
    await saveExpense(900);
    expect(card()).toContain("Today · Pending sync");
    await find("last-saved-action").trigger("click");
    await settle();
    expect(find("rule-save").element.disabled).toBe(true);

    expensesApi.postExpense.mockImplementationOnce(async (expense) => {
      recorded.set(expense.client_expense_id, expense);
      return { status: "ok" };
    });
    expensesApi.postExpense.mockImplementationOnce(async () => {
      throw new Error("connection lost");
    });
    online = true;
    await flushQueue();
    await settle();
    expect(useQueueStore().items).toHaveLength(1);
    expect(card()).toContain("900 RSD Today · Pending sync");
    expect(find("rule-save").element.disabled).toBe(true);

    await flushQueue();
    await settle();
    expect(card()).not.toContain("Pending sync");
    expect(find("rule-save").element.disabled).toBe(false);
    expect(plainText(find("rule-source"))).toContain("900 RSD");
  });

  it("shows what the server holds when it rejects the entry as a conflict", async () => {
    await openAdd();
    expensesApi.postExpense.mockImplementationOnce(async (expense) => {
      recorded.set(expense.client_expense_id, { ...expense, amount: 850 });
      throw httpError(409);
    });
    await saveExpense(900);
    expect(card()).toContain("850 RSD");
    expect(card()).not.toContain("Pending sync");
  });

  it("stays pending when the server refuses the entry", async () => {
    await openAdd();
    expensesApi.postExpense.mockRejectedValue(httpError(422, "Unknown category"));
    await saveExpense(900);
    expect(card()).toContain("Pending sync");
  });

  it("counts an expense another flush sent during the save as sent", async () => {
    online = false;
    await openAdd();
    const queue = useQueueStore();
    const enqueue = queue.enqueue;
    vi.spyOn(queue, "enqueue").mockImplementation(async (entry) => {
      const id = await enqueue(entry);
      const item = queue.items.find((queued) => queued.client_expense_id === id);
      recorded.set(id, item);
      await queue.remove(item.id);
      return id;
    });
    await saveExpense(900);
    expect(card()).toContain("900 RSD Today");
    expect(card()).not.toContain("Pending sync");
  });

  it("stops waiting when another tab sent the expense", async () => {
    online = false;
    await openAdd();
    await saveExpense(900);
    expect(card()).toContain("Pending sync");
    const queue = useQueueStore();
    const [item] = queue.items;
    recorded.set(item.client_expense_id, item);
    // The other tab drains the shared queue; this tab's store holds its own copy of the list.
    await resetQueueStore();
    const other = createPinia();
    setActivePinia(other);
    await useQueueStore().remove(item.id);
    setActivePinia(pinia);
    online = true;
    await flushQueue();
    await settle();
    expect(expensesApi.postExpense).not.toHaveBeenCalled();
    expect(card()).toContain("900 RSD Today");
    expect(card()).not.toContain("Pending sync");
  });

  it("stops waiting after a reload when the expense was sent elsewhere", async () => {
    online = false;
    await openAdd();
    await saveExpense(900);
    const [item] = useQueueStore().items;
    recorded.set(item.client_expense_id, item);
    await useQueueStore().remove(item.id);
    wrapper.unmount();
    pinia = createPinia();
    setActivePinia(pinia);
    await openAdd();
    expect(card()).toContain("900 RSD Today");
    expect(card()).not.toContain("Pending sync");
    expect(api.fetchPrefill).not.toHaveBeenCalled();
  });

  it("checks the expense with the server only while online", async () => {
    online = false;
    await openAdd();
    await saveExpense(900);
    const lastSaved = useLastSavedStore();
    lastSaved.markSynced(lastSaved.expense.client_expense_id);
    recorded.set(lastSaved.expense.client_expense_id, { ...useQueueStore().items[0] });
    await settle();
    expect(api.fetchPrefill).not.toHaveBeenCalled();
    online = true;
    window.dispatchEvent(new Event("online"));
    await settle();
    expect(api.fetchPrefill).toHaveBeenCalled();
    expect(lastSaved.expense.checked).toBe(true);
  });

  it("is restored after a reload with its sync state", async () => {
    online = false;
    await openAdd();
    await saveExpense(900);
    wrapper.unmount();
    pinia = createPinia();
    setActivePinia(pinia);
    await openAdd();
    expect(card()).toContain("900 RSD Today · Pending sync");
    online = true;
    await flushQueue();
    await settle();
    expect(card()).not.toContain("Pending sync");
  });
});
