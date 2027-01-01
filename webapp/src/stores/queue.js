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

  const turns = new Map();

  /**
   * Runs work on the stored entry while nothing else sends or changes it.
   * Resolves to undefined when the entry has left the queue.
   */
  function withEntry(id, work) {
    const turn = (turns.get(id) ?? Promise.resolve()).then(async () => {
      const entry = await db.read(id);
      return entry && work(entry);
    });
    turns.set(id, turn.catch(() => {}));
    return turn;
  }

  /** Puts corrected values in the entry's place. False when it has left the queue. */
  async function correct(id, values) {
    const done = await withEntry(id, async () => {
      await update(id, { ...values, send_error: undefined });
      return true;
    });
    return Boolean(done);
  }

  /** Drops an unsent entry. False when it has left the queue. */
  async function discard(id) {
    const done = await withEntry(id, async () => {
      await remove(id);
      return true;
    });
    return Boolean(done);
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
    withEntry,
    correct,
    discard,
    count,
  };
});
