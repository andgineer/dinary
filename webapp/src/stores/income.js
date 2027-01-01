import { defineStore } from "pinia";
import { ref } from "vue";
import { mayHaveSucceeded } from "../api/_request.js";
import { createIncome, deleteIncome, listIncomes, updateIncome } from "../api/income.js";
import { reportReloads, usePagedList } from "../composables/usePagedList.js";
import { useStaleCache } from "../composables/useStaleCache.js";
import { useAnalyticsStore } from "./analytics.js";
import { useToastStore } from "./toast.js";

const CACHE_KEY = "dinary:income:v2";
const DIRTY_KEY = "dinary:income:dirty";
const FETCHED_KEY = "dinary:income:fetchedAt";

/** The income the server already holds for a repeated save with other data, if that is the error. */
export function storedIncome(err) {
  return err?.status === 409 ? (err.detail?.income ?? null) : null;
}

export const useIncomeStore = defineStore("income", () => {
  const { dirtyFlag, lastFetchedAt, markDirty, beginFetch, stampFresh, isStale, readCache, writeCache, clearCache } =
    useStaleCache({ dirtyKey: DIRTY_KEY, fetchedKey: FETCHED_KEY, dataKey: CACHE_KEY });

  const cached = readCache();
  const fromCache = ref(Array.isArray(cached?.items) && cached.items.length > 0);

  const list = usePagedList({
    fetchPage: async (range) => {
      const fetchToken = beginFetch();
      return { ...(await listIncomes(range)), fetchToken };
    },
    loadError: "Failed to load incomes",
    cached,
    persist: _persist,
    onPage: (data) => stampFresh(data.fetchToken),
  });
  const { items, page, hasMore, loading, loadNextPage } = list;

  function _persist() {
    writeCache({ items: items.value, hasMore: hasMore.value, page: page.value });
  }

  async function loadIfNeeded() {
    if (isStale()) reset();
    else if (page.value > 0) return;
    await loadNextPage();
  }

  async function _save(write, failureText) {
    try {
      await write();
    } catch (err) {
      useToastStore().show(err?.message || failureText, "error");
      throw err;
    }
    useAnalyticsStore().markDirty();
  }

  async function add(payload) {
    try {
      await _save(() => createIncome(payload), "Failed to save income");
    } catch (err) {
      if (storedIncome(err)) {
        useAnalyticsStore().markDirty();
        markDirty();
        void list.reload();
      } else if (mayHaveSucceeded(err)) {
        markDirty();
      }
      throw err;
    }
    void reportReloads([list.reload()], markDirty);
  }

  async function patch(id, payload) {
    await _save(() => updateIncome(id, payload), "Failed to update income");
    void reportReloads([list.reload()], markDirty);
  }

  async function remove(id) {
    const undisturbed = list.watchLoads();
    await _save(() => deleteIncome(id), "Failed to delete income");
    void reportReloads([list.removeRows((i) => i.id === id, undisturbed)], markDirty);
  }

  function reset() {
    list.reset();
    clearCache();
  }

  return {
    items,
    hasMore,
    page,
    loading,
    fromCache,
    dirtyFlag,
    lastFetchedAt,
    loadIfNeeded,
    loadNextPage,
    add,
    patch,
    remove,
    reset,
  };
});
