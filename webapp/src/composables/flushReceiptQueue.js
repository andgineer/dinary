// Flush the offline receipt URL queue to the server.
// Retains items on network failure so they are retried on the
// next online event or retry timer tick.  Duplicate responses (200/409)
// are treated as success and removed from the local queue.

import { postReceipt } from "../api/receipts.js";
import { ServerUnreachable } from "../api/serverReach.js";
import { useAnalyticsStore } from "../stores/analytics.js";
import { useReceiptQueueStore } from "../stores/receiptQueue.js";
import { useToastStore } from "../stores/toast.js";
import { useLlmStore } from "../stores/llm.js";
import { useRecurringStore } from "../stores/recurring.js";
import { useReviewStore } from "../stores/review.js";
import { parseReceiptUrl } from "./receipt.js";
import { reportNetworkFailure, reportNetworkSuccess } from "./swHealth.js";

let _inFlight = false;

async function readQueue(queue) {
  try {
    await queue.refresh();
  } catch (err) {
    const reason = err?.message || err;
    throw new Error(`Queued receipts could not be read and will be sent later: ${reason}`, {
      cause: err,
    });
  }
}

export async function flushReceiptQueue() {
  if (_inFlight) return;
  _inFlight = true;
  const queue = useReceiptQueueStore();
  const toast = useToastStore();
  queue.lastFlushError = null;
  try {
    await readQueue(queue);
    for (const item of [...queue.items]) {
      try {
        const body = await postReceipt({ client_receipt_id: item.client_receipt_id, url: item.url });
        await queue.remove(item.id);
        reportNetworkSuccess();
        let amountLabel = "";
        try {
          const { amount, currency } = parseReceiptUrl(item.url);
          amountLabel = ` · ${amount.toLocaleString()} ${currency}`;
        } catch { /* URL may not be decodable */ }
        if (body?.status === "duplicate") {
          toast.show(`Receipt already recorded${amountLabel}`, "info");
        } else {
          useLlmStore().markDirty();
          useReviewStore().markDirty();
          useAnalyticsStore().markDirty();
          useRecurringStore().markDirty();
          toast.show(`Receipt saved${amountLabel}`, "success");
        }
      } catch (err) {
        // 409 conflict — receipt already registered with a different URL; discard locally.
        if (err?.status === 409) {
          await queue.remove(item.id);
          continue;
        }
        throw err;
      }
    }
  } catch (err) {
    if (err instanceof ServerUnreachable && err.kind === "unreachable") reportNetworkFailure();
    queue.lastFlushError = err;
    toast.show(err?.message || "Receipt send failed", "error");
  } finally {
    _inFlight = false;
  }
}

export function _resetForTest() {
  _inFlight = false;
}
