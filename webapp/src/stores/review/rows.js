import { ref } from "vue";
import { getReviewFeed } from "../../api/review.js";
import { usePagedList } from "../../composables/usePagedList.js";
import { useStaleCache } from "../../composables/useStaleCache.js";
import { useAnalyticsStore } from "../analytics.js";
import { useLlmStore } from "../llm.js";
import { useRecurringStore } from "../recurring.js";

const CACHE_KEY = "dinary:review:v1";
const DIRTY_KEY = "dinary:review:dirty";
const FETCHED_KEY = "dinary:review:fetchedAt";
const EMPTY_QUEUE = { pending: 0, in_progress: 0, sleeping: 0, poisoned: 0 };

export function rowKey(row) {
  return `${row.review_kind ?? "rule"}:${row.id}`;
}

export function useReviewRows({ loadStuckReceipts }) {
  const cache = useStaleCache({ dirtyKey: DIRTY_KEY, fetchedKey: FETCHED_KEY, dataKey: CACHE_KEY });
  const stored = cache.readCache();
  const cached = Array.isArray(stored?.items) && stored.items.length > 0 ? stored : null;
  const doubtfulCount = ref(cached?.doubtfulCount ?? 0);
  const receiptsQueue = ref(cached?.receiptsQueue ?? { ...EMPTY_QUEUE });

  const list = usePagedList({
    fetchPage: async (range) => {
      const fetchToken = cache.beginFetch();
      return { ...(await getReviewFeed(range)), fetchToken };
    },
    loadError: "Failed to load review feed",
    cached,
    keyOf: rowKey,
    persist,
    onPage,
  });

  function persist() {
    cache.writeCache({
      items: list.items.value,
      doubtfulCount: doubtfulCount.value,
      receiptsQueue: receiptsQueue.value,
      hasMore: list.hasMore.value,
      page: list.page.value,
    });
  }

  async function onPage(data, page) {
    doubtfulCount.value = data.doubtful_count ?? doubtfulCount.value;
    const queue = data.receipts_queue ?? { ...EMPTY_QUEUE };
    receiptsQueue.value = queue;
    cache.stampFresh(data.fetchToken);
    const processing = queue.pending > 0 || queue.in_progress > 0 || queue.sleeping > 0;
    if (processing || queue.poisoned > 0) {
      cache.markDirty();
      useLlmStore().markDirty();
    }
    if (processing) {
      useAnalyticsStore().markDirty();
      useRecurringStore().markDirty();
    }
    if (page === 1) await loadStuckReceipts();
  }

  function removeReviewed(matches, count) {
    list.items.value = list.items.value.filter((row) => !matches(row));
    doubtfulCount.value = Math.max(0, doubtfulCount.value - count);
  }

  function reset() {
    list.reset();
    doubtfulCount.value = 0;
    receiptsQueue.value = { ...EMPTY_QUEUE };
    cache.lastFetchedAt.value = null;
    cache.clearCache();
    try {
      localStorage.removeItem(FETCHED_KEY);
    } catch {}
  }

  return { ...list, cache, doubtfulCount, receiptsQueue, removeReviewed, reset };
}
