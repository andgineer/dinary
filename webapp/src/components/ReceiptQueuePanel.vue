<script setup>
import { ref } from "vue";
import CategorySheet from "./CategorySheet.vue";
import { useOnline } from "../composables/useOnline.js";
import { useReviewStore } from "../stores/review.js";
import { useToastStore } from "../stores/toast.js";

const reviewStore = useReviewStore();
const toast = useToastStore();
const { isOnline } = useOnline();

const STATUS_LABELS = { pending: "queued", in_progress: "processing", poisoned: "failed" };
const STATUS_CHIP_CLASSES = {
  pending: "queue-chip--ready",
  in_progress: "queue-chip--processing",
  poisoned: "queue-chip--failed",
};

function statusLabel(status) {
  return STATUS_LABELS[status] ?? status;
}

function statusChipClass(status) {
  return STATUS_CHIP_CLASSES[status] ?? "";
}

function formatAge(iso) {
  if (!iso) return "";
  const then = new Date(iso.includes("T") ? iso : `${iso.replace(" ", "T")}Z`);
  const diffMin = Math.floor((Date.now() - then.getTime()) / 60_000);
  if (diffMin < 1) return "just now";
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHours = Math.floor(diffMin / 60);
  if (diffHours < 24) return `${diffHours}h ago`;
  return `${Math.floor(diffHours / 24)}d ago`;
}

const resolveItem = ref(null);
const categorySheetOpen = ref(false);

function openResolve(item) {
  if (!isOnline.value) { toast.show("Not available offline", "info"); return; }
  resolveItem.value = item;
  categorySheetOpen.value = true;
}

async function onCategorySelect(categoryId) {
  const item = resolveItem.value;
  if (!item) return;
  try {
    await reviewStore.resolveStuckReceipt(item.receipt_id, { categoryId });
  } catch (err) {
    toast.show(err?.message || "Resolve failed", "error");
  }
}
</script>

<template>
  <div
    v-if="reviewStore.receiptsQueue.pending > 0 || reviewStore.receiptsQueue.in_progress > 0 || reviewStore.receiptsQueue.sleeping > 0 || reviewStore.receiptsQueue.poisoned > 0"
    class="queue-section"
    data-testid="queue-section"
  >
    <div class="queue-header">
      <span class="queue-label">RECEIPT QUEUE</span>
    </div>
    <div class="queue-chips">
      <span v-if="reviewStore.receiptsQueue.pending > 0" class="queue-chip queue-chip--ready">{{ reviewStore.receiptsQueue.pending }} queued</span>
      <span v-if="reviewStore.receiptsQueue.in_progress > 0" class="queue-chip queue-chip--processing">{{ reviewStore.receiptsQueue.in_progress }} processing</span>
      <span v-if="reviewStore.receiptsQueue.sleeping > 0" class="queue-chip queue-chip--sleeping">{{ reviewStore.receiptsQueue.sleeping }} sleeping</span>
      <span v-if="reviewStore.receiptsQueue.poisoned > 0" class="queue-chip queue-chip--failed">{{ reviewStore.receiptsQueue.poisoned }} failed</span>
    </div>
  </div>

  <div
    v-if="reviewStore.stuckReceipts.length > 0"
    class="stuck-section"
    data-testid="stuck-section"
  >
    <div class="stuck-header">
      <span class="stuck-label">STUCK RECEIPTS</span>
    </div>
    <div
      v-for="item in reviewStore.stuckReceipts"
      :key="item.receipt_id"
      class="stuck-row"
      data-testid="stuck-row"
    >
      <div class="stuck-row-main">
        <span
          class="stuck-store"
          :class="{ 'stuck-store--placeholder': !item.store_name_raw }"
        >{{ item.store_name_raw || "Store name: —" }}</span>
        <span class="stuck-amount">
          <template v-if="item.amount != null">
            {{ Number(item.amount).toLocaleString(undefined, { maximumFractionDigits: 2 }) }}
            <span class="stuck-currency">{{ item.currency }}</span>
          </template>
          <template v-else>amount unknown</template>
        </span>
      </div>
      <div class="stuck-row-meta">
        <span class="queue-chip" :class="statusChipClass(item.status)">{{ statusLabel(item.status) }}</span>
        <span v-if="item.retry_count > 0" class="stuck-retries">{{ item.retry_count }} retries</span>
        <span class="stuck-age">{{ formatAge(item.created_at) }}</span>
        <button
          type="button"
          class="stuck-resolve-btn"
          data-testid="stuck-resolve-btn"
          :disabled="item.amount == null"
          @click="openResolve(item)"
        >
          Save as expense
        </button>
      </div>
      <div v-if="item.last_error" class="stuck-reason">{{ item.last_error }}</div>
    </div>
  </div>

  <CategorySheet
    :open="categorySheetOpen"
    title="Select category"
    @select="onCategorySelect"
    @close="categorySheetOpen = false"
  />
</template>

<style scoped>
.queue-section {
  margin-bottom: 0.5rem;
}

.queue-header {
  display: flex;
  align-items: center;
  padding: 0.5rem 0.25rem 0.4rem;
}

.queue-label {
  font-size: 0.65rem;
  font-weight: 700;
  letter-spacing: 0.07em;
  text-transform: uppercase;
  color: var(--muted);
}

.queue-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem;
  padding: 0 0.25rem 0.75rem;
}

.queue-chip {
  font-size: 0.72rem;
  font-weight: 600;
  padding: 0.2rem 0.55rem;
  border-radius: 999px;
  border: 1px solid currentColor;
}

.queue-chip--ready { color: var(--accent); }
.queue-chip--processing { color: var(--text); }
.queue-chip--sleeping { color: var(--muted); }
.queue-chip--failed { color: var(--error); }

.stuck-section {
  margin-bottom: 0.75rem;
}

.stuck-header {
  display: flex;
  align-items: center;
  padding: 0.5rem 0.25rem 0.4rem;
}

.stuck-label {
  font-size: 0.65rem;
  font-weight: 700;
  letter-spacing: 0.07em;
  text-transform: uppercase;
  color: var(--warning);
}

.stuck-row {
  padding: 0.6rem 0.75rem;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: var(--field);
  margin-bottom: 0.5rem;
}

.stuck-row-main {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  margin-bottom: 0.35rem;
}

.stuck-store {
  font-size: 0.85rem;
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.stuck-store--placeholder {
  font-weight: 400;
  font-style: italic;
  color: var(--muted);
}

.stuck-amount {
  font-family: var(--font-num);
  font-size: 0.85rem;
  flex-shrink: 0;
}

.stuck-currency {
  font-size: 0.7rem;
  color: var(--muted-2);
  margin-left: 2px;
}

.stuck-row-meta {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  flex-wrap: wrap;
}

.stuck-retries,
.stuck-age {
  font-size: 0.7rem;
  color: var(--muted);
}

.stuck-reason {
  margin-top: 0.35rem;
  font-size: 0.72rem;
  color: var(--muted);
  overflow: hidden;
  text-overflow: ellipsis;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}

.stuck-resolve-btn {
  margin-left: auto;
  padding: 0.3rem 0.75rem;
  background: rgba(96, 165, 250, 0.15);
  border: 1px solid rgba(96, 165, 250, 0.3);
  border-radius: 999px;
  color: #60a5fa;
  font-size: 0.75rem;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.12s;
}

.stuck-resolve-btn:hover:not(:disabled) {
  background: rgba(96, 165, 250, 0.25);
}

.stuck-resolve-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
</style>
