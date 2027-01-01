import { defineStore } from "pinia";
import { shallowRef } from "vue";
import { fetchPrefill } from "../api/recurring.js";

const KEY = "dinary:lastSaved:v1";

const isText = (value) => typeof value === "string" && value !== "";

// Everything the card shows or acts on must be there, or the stored value is dropped.
function isUsable(stored) {
  return (
    isText(stored?.client_expense_id) &&
    typeof stored.date === "string" &&
    /^\d{4}-\d{2}-\d{2}$/.test(stored.date) &&
    Number.isFinite(stored.amount) &&
    isText(stored.currency) &&
    typeof stored.category_name === "string" &&
    (stored.category_id == null || Number.isInteger(stored.category_id)) &&
    ["synced", "checked", "eligible", "has_rule"].every((key) => typeof stored[key] === "boolean")
  );
}

function readStored() {
  try {
    const stored = JSON.parse(localStorage.getItem(KEY));
    return isUsable(stored) ? stored : null;
  } catch {
    return null;
  }
}

/** The expense most recently saved on this device. It survives a reload, as the queue does. */
export const useLastSavedStore = defineStore("lastSaved", () => {
  const expense = shallowRef(readStored());

  function set(value) {
    expense.value = value;
    try {
      if (value) localStorage.setItem(KEY, JSON.stringify(value));
      else localStorage.removeItem(KEY);
    } catch {}
  }

  function record(entry, { synced }) {
    set({
      client_expense_id: entry.client_expense_id,
      date: entry.expense_datetime.slice(0, 10),
      amount: entry.amount,
      currency: entry.currency,
      category_id: entry.category_id,
      category_name: entry.category_name,
      synced,
      checked: false,
      eligible: true,
      has_rule: false,
    });
  }

  function markSynced(clientExpenseId) {
    if (expense.value?.client_expense_id !== clientExpenseId) return;
    set({ ...expense.value, synced: true, checked: false });
  }

  function forget(clientExpenseId) {
    if (expense.value?.client_expense_id === clientExpenseId) set(null);
  }

  // Another tab, or this one before a reload, may have sent the expense from the shared queue.
  function settle(queuedItems) {
    const shown = expense.value;
    if (!shown || shown.synced) return;
    if (queuedItems.some((item) => item.client_expense_id === shown.client_expense_id)) return;
    set({ ...shown, synced: true, checked: false });
  }

  function requestCheck() {
    if (expense.value?.checked) set({ ...expense.value, checked: false });
  }

  /** Reads the recorded expense, which may have been edited or deleted, and its reminder. */
  async function check() {
    const target = expense.value;
    if (!target?.synced || target.checked) return;
    let result;
    try {
      result = await fetchPrefill({ client_expense_id: target.client_expense_id });
    } catch (err) {
      if (expense.value !== target) return;
      if (err?.status === 404) set(null);
      if (err?.status === 422) set({ ...target, checked: true, eligible: false, has_rule: false });
      return;
    }
    if (expense.value !== target) return;
    const { date, amount, currency, category_id, category_name } = result.expense;
    set({
      ...target,
      date,
      amount,
      currency,
      category_id,
      category_name,
      checked: true,
      eligible: true,
      has_rule: result.existing_rule !== null,
    });
  }

  return { expense, record, markSynced, forget, settle, requestCheck, check };
});
