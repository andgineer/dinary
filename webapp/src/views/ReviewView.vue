<script setup>
import { computed, onMounted, ref } from "vue";
import { useReviewStore } from "../stores/review.js";
import { groupByReceipt } from "../composables/receiptGroups.js";
import { useInfiniteScroll } from "../composables/useInfiniteScroll.js";
import { useOnline } from "../composables/useOnline.js";
import { useToastStore } from "../stores/toast.js";
import RuleRow from "../components/RuleRow.vue";
import ExpenseRow from "../components/ExpenseRow.vue";
import ExpenseEditSheet from "../components/ExpenseEditSheet.vue";
import ReceiptQueuePanel from "../components/ReceiptQueuePanel.vue";
import IconBtn from "../components/IconBtn.vue";

const reviewStore = useReviewStore();
const { isOnline } = useOnline();
const toast = useToastStore();

const doubtfulItems = computed(() => reviewStore.items.filter((i) => i.is_doubtful));
const doubtfulRules = computed(() =>
  doubtfulItems.value.filter((i) => i.review_kind !== "expense_correction"),
);

const expenseRows = computed(() => groupByReceipt(reviewStore.expenses));

const expenseEditOpen = ref(false);
const editingExpense = ref(null);
const editingSuggestions = ref([]);
const editingRuleItem = ref(null);

const { sentinel: rulesSentinel, start: startRulesScroll } = useInfiniteScroll({
  items: () => reviewStore.items,
  canLoad: () => !reviewStore.loading && reviewStore.hasMore,
  loadNextPage: () => reviewStore.loadNextPage(),
});
const { sentinel: expensesSentinel, start: startExpensesScroll } = useInfiniteScroll({
  items: () => reviewStore.expenses,
  canLoad: () => !reviewStore.expensesLoading && reviewStore.expensesHasMore,
  loadNextPage: () => reviewStore.loadExpensesNextPage(),
});

function openExpenseEdit(expense, suggestions = [], ruleItem = null) {
  if (!isOnline.value) { toast.show("Not available offline", "info"); return; }
  editingExpense.value = expense;
  editingSuggestions.value = suggestions;
  editingRuleItem.value = ruleItem;
  expenseEditOpen.value = true;
}

function openReviewItem(item) {
  if (item.review_kind === "expense_correction") {
    openExpenseEdit(item);
    return;
  }
  openExpenseEdit(null, item.alternative_categories ?? [], item);
}

function closeExpenseEdit() {
  expenseEditOpen.value = false;
  editingExpense.value = null;
  editingSuggestions.value = [];
  editingRuleItem.value = null;
}

async function approveItem({ item, categoryId }) {
  if (!navigator.onLine) { toast.show("Not available offline", "info"); return; }
  await reviewStore.correct(item, categoryId);
  window.dispatchEvent(new Event("online"));
}

async function handleConfirmAll() {
  if (!navigator.onLine) { toast.show("Not available offline", "info"); return; }
  const ruleIds = doubtfulRules.value.map((i) => i.id);
  await reviewStore.confirmAll(ruleIds);
  window.dispatchEvent(new Event("online"));
}

function formatDate(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return `${d.getDate()} ${d.toLocaleString("en", { month: "short" })}`;
}

async function forceRefresh() {
  if (!navigator.onLine) { toast.show("Not available offline", "info"); return; }
  reviewStore.reset();
  await Promise.all([reviewStore.loadNextPage(), reviewStore.loadExpensesNextPage()]);
  window.dispatchEvent(new Event("online"));
}

onMounted(async () => {
  if (isOnline.value) {
    await Promise.all([reviewStore.loadIfNeeded(), reviewStore.loadExpensesIfNeeded()]);
  }
  startRulesScroll();
  startExpensesScroll();
});
</script>

<template>
  <div class="review-view" data-testid="review-view">
    <ReceiptQueuePanel />

    <div class="review-header">
      <div
        v-if="reviewStore.doubtfulCount > 0"
        class="section-header section-header--warning"
      >
        <span class="section-label">NEEDS REVIEW</span>
        <span class="section-badge">{{ reviewStore.doubtfulCount }}</span>
        <span class="section-sort">by impact</span>
      </div>
      <IconBtn
        icon="refresh"
        tone="muted"
        label="Refresh"
        :disabled="reviewStore.loading"
        @click="forceRefresh()"
      />
    </div>

    <template v-for="item in reviewStore.items" :key="`${item.review_kind ?? 'rule'}:${item.id}`">
      <RuleRow
        :item="item"
        @tap="openReviewItem(item)"
        @approve="approveItem($event)"
      />
    </template>

    <div v-if="reviewStore.loading" class="skeleton-rows" aria-label="Loading">
      <div class="skeleton-row" />
      <div class="skeleton-row" />
    </div>

    <div ref="rulesSentinel" class="scroll-sentinel" aria-hidden="true" />

    <div
      v-if="!reviewStore.hasMore && !reviewStore.loading && doubtfulRules.length > 0"
      class="confirm-all-wrap"
    >
      <button
        type="button"
        class="confirm-all-btn"
        data-testid="confirm-all-btn"
        @click="handleConfirmAll"
      >
        Confirm all ({{ doubtfulRules.length }})
      </button>
    </div>

    <!-- Expenses section -->
    <div class="section-header expenses-header">
      <span class="section-label">EXPENSES</span>
    </div>

    <template v-for="item in expenseRows" :key="item.key">
      <ExpenseRow
        v-if="item.type === 'single'"
        :expense="item.expense"
        @tap="openExpenseEdit(item.expense)"
      />
      <div v-else class="receipt-group">
        <div class="receipt-group-header">
          <span v-if="item.date" class="receipt-group-date">{{ formatDate(item.date) }}</span>
          <span class="receipt-group-store">{{ item.store }}</span>
          <span class="receipt-group-total">
            {{ item.total.toLocaleString(undefined, { maximumFractionDigits: 2 }) }}
            <span class="receipt-group-currency">{{ item.currency }}</span>
          </span>
        </div>
        <ExpenseRow
          v-for="expense in item.expenses"
          :key="expense.id"
          :expense="expense"
          :hide-store="true"
          :hide-date="true"
          class="receipt-group-row"
          @tap="openExpenseEdit(expense)"
        />
      </div>
    </template>

    <div v-if="reviewStore.expensesLoading" class="skeleton-rows" aria-label="Loading expenses">
      <div class="skeleton-row" />
    </div>

    <div
      v-if="!reviewStore.expensesLoading && !reviewStore.expensesHasMore && reviewStore.expenses.length === 0"
      class="empty-state"
    >
      <p class="empty-text">No expenses yet</p>
    </div>

    <div ref="expensesSentinel" class="scroll-sentinel" aria-hidden="true" />
  </div>

  <ExpenseEditSheet
    :open="expenseEditOpen"
    :expense="editingExpense"
    :suggestions="editingSuggestions"
    :rule-item="editingRuleItem"
    @close="closeExpenseEdit"
  />
</template>

<style scoped>
.review-view {
  padding-bottom: 2rem;
}

.review-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 0.25rem;
  margin-bottom: 0.5rem;
}

.expenses-header {
  margin-top: 1.5rem;
  margin-bottom: 0.5rem;
}

.section-header {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  padding: 0 0.25rem;
  flex: 1;
}

.section-label {
  font-size: 0.6875rem;
  font-weight: 700;
  letter-spacing: 0.07em;
  text-transform: uppercase;
}

.section-header--warning .section-label {
  color: var(--warning);
}

.section-badge {
  background: var(--warning);
  color: #000;
  font-size: 0.65rem;
  font-weight: 700;
  padding: 1px 5px;
  border-radius: 999px;
  min-width: 18px;
  text-align: center;
}

.section-sort {
  margin-left: auto;
  font-size: 0.7rem;
  color: var(--muted);
}

.empty-state {
  padding: 3rem 1rem;
  text-align: center;
}

.empty-text {
  color: var(--muted);
  font-size: 0.9rem;
}

.skeleton-rows {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}

.skeleton-row {
  height: 72px;
  background: var(--field);
  border-radius: 10px;
  border: 1px solid var(--border);
  animation: skeleton-pulse 1.4s ease-in-out infinite;
}

@keyframes skeleton-pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.4; }
}

.scroll-sentinel {
  height: 1px;
}

.confirm-all-wrap {
  padding: 0.75rem 0;
  display: flex;
  justify-content: center;
}

.confirm-all-btn {
  padding: 0.5rem 1.5rem;
  background: rgba(96, 165, 250, 0.15);
  border: 1px solid rgba(96, 165, 250, 0.3);
  border-radius: 999px;
  color: #60a5fa;
  font-size: 0.85rem;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.12s;
}

.confirm-all-btn:hover {
  background: rgba(96, 165, 250, 0.25);
}

/* ── Receipt groups ── */
.receipt-group {
  margin-bottom: 0.5rem;
  border-radius: 10px;
  border: 1px solid rgba(96, 165, 250, 0.3);
  overflow: hidden;
}

.receipt-group-header {
  display: flex;
  align-items: center;
  padding: 0.35rem 0.75rem;
  background: rgba(96, 165, 250, 0.1);
  border-bottom: 1px solid rgba(96, 165, 250, 0.2);
}

.receipt-group-date {
  font-size: 0.72rem;
  font-weight: 600;
  color: var(--muted);
  white-space: nowrap;
  flex-shrink: 0;
  margin-right: 0.4rem;
}

.receipt-group-store {
  font-size: 0.72rem;
  font-weight: 600;
  color: var(--muted);
  text-transform: uppercase;
  letter-spacing: 0.04em;
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.receipt-group-total {
  font-family: var(--font-num);
  font-size: 0.72rem;
  color: var(--muted);
  flex-shrink: 0;
  margin-left: 0.5rem;
}

.receipt-group-currency {
  font-size: 0.65rem;
  color: var(--muted-2);
  margin-left: 2px;
}

.receipt-group :deep(.row-wrap) {
  border: none;
  border-radius: 0;
  margin-bottom: 0;
  border-top: 1px solid var(--border);
}

.receipt-group :deep(.row-wrap:first-child) {
  border-top: none;
}

.receipt-group :deep(.row-wrap--warning) {
  border-left: 4px solid var(--warning);
}
</style>
