import { ref } from "vue";
import { getReceiptQueue } from "../../api/receipts.js";
import { useToastStore } from "../toast.js";

export function useStuckReceipts() {
  const items = ref([]);
  const loading = ref(false);

  async function load() {
    if (loading.value) return;
    loading.value = true;
    try {
      const data = await getReceiptQueue({ page: 1, pageSize: 20 });
      items.value = data.items ?? [];
    } catch (err) {
      if (navigator.onLine) {
        useToastStore().show(err?.message || "Failed to load stuck receipts", "error");
      }
    } finally {
      loading.value = false;
    }
  }

  function remove(receiptId) {
    items.value = items.value.filter((item) => item.receipt_id !== receiptId);
  }

  return { items, loading, load, remove };
}
