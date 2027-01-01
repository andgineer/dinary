import { defineStore } from "pinia";
import { ref } from "vue";
import { confirmAllRules, approveRule } from "../api/review.js";
import { correctCategory, editExpense } from "../api/expenseCorrections.js";
import { deleteExpense as apiDeleteExpense } from "../api/expenses.js";
import {
  deleteReceipt as apiDeleteReceipt,
  resolveReceipt as apiResolveReceipt,
} from "../api/receipts.js";
import { reportReloads } from "../composables/usePagedList.js";
import { useToastStore } from "./toast.js";
import { useCatalogStore } from "./catalog.js";
import { useAnalyticsStore } from "./analytics.js";
import { useLastSavedStore } from "./lastSaved.js";
import { useRecurringStore } from "./recurring.js";
import { useReviewExpenses } from "./review/expenses.js";
import { rowKey, useReviewRows } from "./review/rows.js";
import { useStuckReceipts } from "./review/stuckReceipts.js";

export const useReviewStore = defineStore("review", () => {
  const stuck = useStuckReceipts();
  const rows = useReviewRows({ loadStuckReceipts: stuck.load });
  const expenses = useReviewExpenses();
  const { dirtyFlag, lastFetchedAt, markDirty, isStale } = rows.cache;
  const openRowId = ref(null);

  function _markLedgerChanged() {
    useAnalyticsStore().markDirty();
    useRecurringStore().markDirty();
    useLastSavedStore().requestCheck();
  }

  // The save is already done, so callers do not wait for the lists.
  function _reloadLists() {
    void reportReloads([rows.reload(), expenses.reload()], markDirty);
  }

  async function loadIfNeeded() {
    if (isStale()) reset();
    else if (rows.page.value > 0) return;
    await rows.loadNextPage();
  }

  async function loadExpensesIfNeeded() {
    if (isStale()) expenses.reset();
    else if (expenses.page.value > 0) return;
    await expenses.loadNextPage();
  }

  // Resolves to whether the correction was saved; a failure has already been shown.
  async function correct(item, categoryId, tagIds) {
    const toast = useToastStore();
    const isExpenseCorrection = item.review_kind === "expense_correction";
    try {
      const result = isExpenseCorrection
        ? await correctCategory(item.expense_id, categoryId, "single")
        : await approveRule(item.id, categoryId, tagIds);
      const count = result?.updated_expenses_count ?? result?.count ?? item.count ?? 1;
      const catName = useCatalogStore().findCategoryById(categoryId)?.name ?? "";
      const suffix = isExpenseCorrection ? "" : " · rule saved";
      rows.removeReviewed((row) => rowKey(row) === rowKey(item), 1);
      _markLedgerChanged();
      toast.show(`Updated ${count} expenses → ${catName}${suffix}`, "success");
      _reloadLists();
      return true;
    } catch (err) {
      toast.show(err?.message || "Correction failed", "error");
      return false;
    }
  }

  function setOpenRow(id) {
    openRowId.value = id;
  }

  async function confirmAll(ruleIds) {
    const toast = useToastStore();
    try {
      const result = await confirmAllRules(ruleIds);
      const confirmedCount = result?.confirmed ?? ruleIds.length;
      rows.removeReviewed(
        (row) => row.review_kind !== "expense_correction" && ruleIds.includes(row.id),
        confirmedCount,
      );
      toast.show(`${confirmedCount} rules confirmed`, "success");
      _reloadLists();
    } catch (err) {
      toast.show(err?.message || "Confirm all failed", "error");
    }
  }

  // Saving an unconfirmed receipt expense that has no rule confirms its category on the
  // server, even when the user did not pick one.
  function _confirmsCategory(id) {
    return (
      rows.items.value.some(
        (row) => row.review_kind === "expense_correction" && row.expense_id === id,
      ) ||
      expenses.items.value.some(
        (e) =>
          e.id === id &&
          e.receipt_id != null &&
          e.rule_id == null &&
          e.confidence_level != null &&
          e.confidence_level < 4,
      )
    );
  }

  async function updateExpense(id, payload, patch = {}) {
    const undisturbed = expenses.watchLoads();
    const decidesCategory =
      payload.update_rule ||
      (payload.category_id != null &&
        (payload.category_selected !== false || _confirmsCategory(id)));
    try {
      await editExpense(id, payload);
    } catch (err) {
      useToastStore().show(err?.message || "Update failed", "error");
      throw err;
    }
    _markLedgerChanged();
    const aligned = expenses.patchRow(id, patch);
    if (decidesCategory) _reloadLists();
    else if (!aligned || !undisturbed()) void reportReloads([expenses.reload()], markDirty);
  }

  async function deleteExpense(id) {
    const undisturbed = expenses.watchLoads();
    await apiDeleteExpense(id);
    _markLedgerChanged();
    markDirty();
    void reportReloads([expenses.removeRows((e) => e.id === id, undisturbed)], markDirty);
  }

  async function resolveStuckReceipt(receiptId, payload) {
    await apiResolveReceipt(receiptId, payload);
    _markLedgerChanged();
    stuck.remove(receiptId);
    useToastStore().show("Expense created", "success");
    _reloadLists();
  }

  async function deleteReceipt(receiptId) {
    await apiDeleteReceipt(receiptId);
    _markLedgerChanged();
    expenses.items.value = expenses.items.value.filter((e) => e.receipt_id !== receiptId);
    _reloadLists();
  }

  function reset() {
    rows.reset();
    expenses.reset();
  }

  return {
    items: rows.items,
    doubtfulCount: rows.doubtfulCount,
    receiptsQueue: rows.receiptsQueue,
    stuckReceipts: stuck.items,
    stuckReceiptsLoading: stuck.loading,
    hasMore: rows.hasMore,
    page: rows.page,
    loading: rows.loading,
    dirtyFlag,
    lastFetchedAt,
    openRowId,
    expenses: expenses.items,
    expensesPage: expenses.page,
    expensesHasMore: expenses.hasMore,
    expensesLoading: expenses.loading,
    markDirty,
    loadIfNeeded,
    loadNextPage: rows.loadNextPage,
    correct,
    confirmAll,
    setOpenRow,
    loadExpensesIfNeeded,
    loadExpensesNextPage: expenses.loadNextPage,
    resetExpenses: expenses.reset,
    updateExpense,
    deleteExpense,
    deleteReceipt,
    loadStuckReceipts: stuck.load,
    resolveStuckReceipt,
    reset,
  };
});
