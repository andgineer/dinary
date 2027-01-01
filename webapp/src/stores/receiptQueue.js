// Offline queue for receipt URLs awaiting server-side classification.
// Uses a separate IndexedDB ("dinary-receipts") so this store is entirely
// independent of the expense queue — receipts carry no catalog state and
// need no catalog_version bump on flush.
import { defineStore } from "pinia";
import { ref } from "vue";
import { createPendingDb } from "../composables/pendingDb.js";

const db = createPendingDb("dinary-receipts", "pending_receipts");

export function _resetForTest() {
  return db.close();
}

async function urlToReceiptId(url) {
  const data = new TextEncoder().encode(url);
  const buf = await crypto.subtle.digest("SHA-256", data);
  return Array.from(new Uint8Array(buf))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

export const useReceiptQueueStore = defineStore("receiptQueue", () => {
  const items = ref([]);
  const lastFlushError = ref(null);

  async function refresh() {
    items.value = await db.readAll();
    return items.value;
  }

  async function enqueue(url) {
    const clientReceiptId = await urlToReceiptId(url);
    const existing = await db.readAll();
    if (existing.some((item) => item.url === url)) return "in-queue";
    await db.add({ client_receipt_id: clientReceiptId, url, queued_at: Date.now() });
    await refresh();
    return "queued";
  }

  async function remove(id) {
    await db.remove(id);
    await refresh();
  }

  async function count() {
    return (await db.readAll()).length;
  }

  return { items, lastFlushError, refresh, enqueue, remove, count };
});
