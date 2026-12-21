<script setup>
import { computed, onMounted, ref, watch } from "vue";
import { Pencil, Repeat } from "@lucide/vue";
import { formatDay, formatMoney, localIsoDay } from "../composables/recurringFormat.js";
import { useNow } from "../composables/useNow.js";
import { useOnline } from "../composables/useOnline.js";
import { useCatalogStore } from "../stores/catalog.js";
import { useLastSavedStore } from "../stores/lastSaved.js";
import { useQueueStore } from "../stores/queue.js";
import RuleSheet from "./RuleSheet.vue";

const store = useLastSavedStore();
const catalog = useCatalogStore();
const queue = useQueueStore();
const { isOnline } = useOnline();
const now = useNow();

const sheetOpen = ref(false);
const sheetSource = ref(null);

const expense = computed(() => store.expense);
const pending = computed(() => expense.value !== null && !expense.value.synced);
const category = computed(
  () => catalog.findCategoryById(expense.value.category_id)?.name ?? expense.value.category_name,
);
const day = computed(() =>
  expense.value.date === localIsoDay(new Date(now.value)) ? "Today" : formatDay(expense.value.date),
);

function openSheet() {
  const { client_expense_id, date, amount, currency } = expense.value;
  sheetSource.value = {
    query: { client_expense_id },
    expense: { date, amount, currency, category_name: category.value },
  };
  sheetOpen.value = true;
}

onMounted(async () => {
  const shown = store.expense;
  const queued = await queue.refresh();
  // A save during the read is not in `queued` yet.
  if (store.expense === shown) store.settle(queued);
});

watch(
  [expense, isOnline],
  () => {
    if (isOnline.value) void store.check();
  },
  { immediate: true },
);
</script>

<template>
  <section v-if="expense" class="last-saved" aria-label="Last saved" data-testid="last-saved">
    <span class="last-saved-eyebrow">Last saved</span>
    <div class="last-saved-row">
      <span class="last-saved-name">{{ category }}</span>
      <span class="last-saved-amount">{{ formatMoney(expense.amount, expense.currency) }}</span>
    </div>
    <div class="last-saved-row">
      <span class="last-saved-day">
        {{ day }}
        <span v-if="pending" class="last-saved-pending" data-testid="last-saved-pending">· Pending sync</span>
      </span>
      <button
        v-if="expense.eligible"
        type="button"
        class="last-saved-action"
        data-testid="last-saved-action"
        @click="openSheet"
      >
        <component :is="expense.has_rule ? Pencil : Repeat" :size="14" aria-hidden="true" />
        {{ expense.has_rule ? "Edit reminder" : "Make recurring" }}
      </button>
    </div>
  </section>

  <RuleSheet
    :open="sheetOpen"
    :source="sheetSource"
    :pending-sync="pending"
    @close="sheetOpen = false"
  />
</template>

<style scoped>
.last-saved {
  padding: 0.6rem 0.75rem 0.25rem;
  background: var(--field);
  border: 1px solid var(--border);
  border-radius: 10px;
}

.last-saved-eyebrow {
  font-size: 0.6875rem;
  font-weight: 700;
  letter-spacing: 0.07em;
  text-transform: uppercase;
  color: var(--muted);
}

.last-saved-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
}

.last-saved-name {
  min-width: 0;
  font-size: 0.9375rem;
  font-weight: 600;
  overflow-wrap: anywhere;
}

.last-saved-amount {
  flex-shrink: 0;
  font-family: var(--font-num);
  font-size: 0.9rem;
  font-weight: 600;
}

.last-saved-day {
  font-size: 0.8rem;
  color: var(--muted);
}

.last-saved-pending {
  white-space: nowrap;
  color: var(--warning);
}

.last-saved-action {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  min-height: 44px;
  flex-shrink: 0;
  padding: 0;
  background: none;
  border: none;
  color: var(--expense);
  font-size: 0.85rem;
  font-weight: 600;
  cursor: pointer;
}
</style>
