import { defineStore } from "pinia";
import { ref } from "vue";
import { createPendingDb } from "../composables/pendingDb.js";

const db = createPendingDb("dinary-v2", "pending_expenses");

export function _resetForTest() {
  return db.close();
}

export const useQueueStore = defineStore("queue", () => {
  const items = ref([]);
  const lastFlushError = ref(null);

  async function refresh() {
    items.value = await db.readAll();
    return items.value;
  }

  async function enqueue(expense) {
    // Idempotency key stamped at enqueue time so a single user action
    // maps to one client_expense_id even across flush retries / restarts.
    const clientExpenseId =
      expense.client_expense_id ||
      (typeof crypto !== "undefined" && crypto.randomUUID
        ? crypto.randomUUID()
        : `cid-${Date.now()}-${Math.random().toString(16).slice(2)}`);
    await db.add({ ...expense, client_expense_id: clientExpenseId, queued_at: Date.now() });
    await refresh();
    return clientExpenseId;
  }

  async function remove(id) {
    await db.remove(id);
    await refresh();
  }

  async function update(id, changes) {
    await db.update(id, changes);
    await refresh();
  }

  async function count() {
    return (await db.readAll()).length;
  }

  return {
    items,
    lastFlushError,
    refresh,
    enqueue,
    remove,
    update,
    count,
  };
});
