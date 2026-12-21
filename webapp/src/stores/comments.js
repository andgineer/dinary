import { defineStore } from "pinia";
import { ref } from "vue";
import { fetchCommentVocabulary } from "../api/expenses.js";
import { useStaleCache } from "../composables/useStaleCache.js";
import { addUse, DEFAULT_HALF_LIFE_DAYS } from "../composables/commentSuggestions.js";
import { useQueueStore } from "./queue.js";

const CACHE_KEY = "dinary:comments:v1";
const DIRTY_KEY = "dinary:comments:dirty";
const FETCHED_KEY = "dinary:comments:fetchedAt";

function localDay(date = new Date()) {
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, "0");
  const d = String(date.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export const useCommentsStore = defineStore("comments", () => {
  const { dirtyFlag, lastFetchedAt, markDirty, beginFetch, stampFresh, isStale, readCache, writeCache } =
    useStaleCache({ dirtyKey: DIRTY_KEY, fetchedKey: FETCHED_KEY, dataKey: CACHE_KEY });
  const cached = readCache();
  const entries = ref(Array.isArray(cached?.comments) ? cached.comments : []);
  const asOf = ref(cached?.as_of ?? null);
  const halfLifeDays = ref(cached?.half_life_days ?? DEFAULT_HALF_LIFE_DAYS);
  let inFlight = null;

  function persist() {
    writeCache({ as_of: asOf.value, half_life_days: halfLifeDays.value, comments: entries.value });
  }

  function applyUse(list, text, categoryId, day) {
    return addUse(list, {
      text,
      categoryId,
      day: day ? String(day).slice(0, 10) : localDay(),
      asOf: asOf.value,
      halfLifeDays: halfLifeDays.value,
    });
  }

  function noteUsed(text, categoryId, day) {
    if (!asOf.value) asOf.value = localDay();
    entries.value = applyUse(entries.value, text, categoryId, day);
    persist();
  }

  async function refresh() {
    const fetchToken = beginFetch();
    const vocab = await fetchCommentVocabulary();
    asOf.value = vocab?.as_of ?? localDay();
    halfLifeDays.value = vocab?.half_life_days ?? DEFAULT_HALF_LIFE_DAYS;
    let list = Array.isArray(vocab?.comments) ? vocab.comments : [];
    // Expenses still waiting in the offline queue are not on the server yet.
    for (const item of useQueueStore().items) {
      if (item.comment) list = applyUse(list, item.comment, item.category_id, item.expense_datetime);
    }
    entries.value = list;
    persist();
    stampFresh(fetchToken);
  }

  async function loadIfNeeded() {
    if (!isStale() || !navigator.onLine) return;
    if (!inFlight) {
      inFlight = refresh().finally(() => {
        inFlight = null;
      });
    }
    await inFlight;
  }

  return { entries, asOf, halfLifeDays, dirtyFlag, lastFetchedAt, markDirty, noteUsed, loadIfNeeded };
});
