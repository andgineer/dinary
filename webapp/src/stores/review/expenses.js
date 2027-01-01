import { getExpensesFeed } from "../../api/review.js";
import { usePagedList } from "../../composables/usePagedList.js";

const CACHE_KEY = "dinary:review:expenses:v1";

function readCache() {
  try {
    const cached = JSON.parse(localStorage.getItem(CACHE_KEY));
    return Array.isArray(cached?.items) && cached.items.length > 0 ? cached : null;
  } catch {
    return null;
  }
}

function compareFeedOrder(a, b) {
  if (a.datetime !== b.datetime) return String(a.datetime) < String(b.datetime) ? 1 : -1;
  return b.id - a.id;
}

export function useReviewExpenses() {
  const list = usePagedList({
    fetchPage: (range) => getExpensesFeed(range),
    loadError: "Failed to load expenses",
    cached: readCache(),
    persist,
  });

  function persist() {
    try {
      localStorage.setItem(
        CACHE_KEY,
        JSON.stringify({
          items: list.items.value,
          page: list.page.value,
          hasMore: list.hasMore.value,
        }),
      );
    } catch {}
  }

  // Returns false when the server's pages may no longer line up with the loaded rows.
  function patchRow(id, patch) {
    const rows = list.items.value.map((e) => (e.id === id ? { ...e, ...patch } : e));
    if ("datetime" in patch) rows.sort(compareFeedOrder);
    list.items.value = rows;
    persist();
    const movedLast = "datetime" in patch && rows.at(-1)?.id === id;
    return !(movedLast && list.hasMore.value);
  }

  function reset() {
    list.reset();
    try {
      localStorage.removeItem(CACHE_KEY);
    } catch {}
  }

  return { ...list, patchRow, reset };
}
