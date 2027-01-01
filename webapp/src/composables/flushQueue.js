// Queue-flush helper. Lives outside the queue store so the store stays
// pure (no API imports). The form/app calls flushQueue() on save and
// on online events; the helper drains the queue store one item at a
// time via the expenses API and triggers a catalog refetch when the
// server hands back a newer catalog_version.

import { postExpense } from "../api/expenses.js";
import { ServerUnreachable } from "../api/serverReach.js";
import { useAnalyticsStore } from "../stores/analytics.js";
import { useCatalogStore } from "../stores/catalog.js";
import { useCommentsStore } from "../stores/comments.js";
import { useLastSavedStore } from "../stores/lastSaved.js";
import { useQueueStore } from "../stores/queue.js";
import { useRecurringStore } from "../stores/recurring.js";
import { useReviewStore } from "../stores/review.js";
import { useToastStore } from "../stores/toast.js";
import { queuedCurrency } from "./queuedExpense.js";
import { reportNetworkFailure, reportNetworkSuccess } from "./swHealth.js";
let _inFlight = false;
let _againRequested = false;

/** Sends the queue. `again` asks a sweep already under way to be followed by another one. */
export async function flushQueue({ again = false } = {}) {
  if (_inFlight) {
    _againRequested ||= again;
    return;
  }
  _inFlight = true;
  const queue = useQueueStore();
  const catalog = useCatalogStore();
  const review = useReviewStore();
  const lastSaved = useLastSavedStore();
  const toast = useToastStore();
  let anyFlushed = false;
  let latestCatalogVersion = -1;
  queue.lastFlushError = null;
  try {
    await queue.refresh();
    lastSaved.settle(queue.items);
    for (const { id } of [...queue.items]) {
      const goOn = await queue.withEntry(id, async (item) => {
        if (typeof item.category_id !== "number") {
          // Pre-Phase-2 queue item without a category_id; the v2 server
          // would 422. Drop it with a one-line operator note.
          await queue.remove(item.id);
          toast.show("Dropped legacy queued entry (please re-enter)", "info");
          return true;
        }
        try {
          const resp = await postExpense({
            client_expense_id: item.client_expense_id,
            amount: item.amount,
            currency: queuedCurrency(item),
            category_id: item.category_id,
            event_id: item.event_id ?? null,
            tag_ids: item.tag_ids ?? [],
            comment: item.comment || "",
            expense_datetime: item.expense_datetime || `${item.date}T12:00:00+01:00`,
          });
          if (typeof resp?.catalog_version === "number") {
            latestCatalogVersion = Math.max(latestCatalogVersion, resp.catalog_version);
          }
          if (resp?.default_group_id != null || resp?.default_category_ids) {
            catalog.applyExpenseDefaults(resp);
          }
          if (Array.isArray(resp?.frequent_categories)) {
            catalog.applyFrequentCategories(resp.frequent_categories);
          }
          await queue.remove(item.id);
          lastSaved.markSynced(item.client_expense_id);
          reportNetworkSuccess();
          anyFlushed = true;
        } catch (err) {
          if (err?.status === 409) {
            await queue.remove(item.id);
            lastSaved.markSynced(item.client_expense_id);
            toast.show("Expense already recorded with different data", "error");
            return true;
          }
          if (err?.status === 422) {
            if (item.send_error !== err.message) {
              await queue.update(item.id, { send_error: err.message });
            }
            if (!item.send_error) toast.show(`Expense rejected: ${err.message}`, "error");
            return true;
          }
          if (err?.status === 401 || err?.status === 302) {
            toast.show("Session expired — please re-open the app to log in", "error");
            return false;
          }
          throw err;
        }
        return true;
      });
      if (goOn === false) break;
    }
  } catch (err) {
    if (err instanceof ServerUnreachable && err.kind === "unreachable") reportNetworkFailure();
    queue.lastFlushError = err;
    toast.show(err?.message || "Send failed", "error");
  } finally {
    _inFlight = false;
  }
  if (anyFlushed) useRecurringStore().markDirty();
  if (latestCatalogVersion > 0 && latestCatalogVersion !== catalog.catalogVersion) {
    await catalog.load();
  }
  if (anyFlushed) {
    review.resetExpenses();
    useAnalyticsStore().markDirty();
    useCommentsStore().markDirty();
  }
  if (_againRequested) {
    _againRequested = false;
    await flushQueue();
  }
}

export function _resetForTest() {
  _inFlight = false;
  _againRequested = false;
}
