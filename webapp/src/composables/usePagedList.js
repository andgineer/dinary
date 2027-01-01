import { ref } from "vue";
import { useToastStore } from "../stores/toast.js";

const PAGE_SIZE = 20;

// Page 0 means that the rows are unconfirmed: the next loaded page is the first one and
// replaces them. A row removed from the middle of a list shifts the server's pages, so
// loading further from there would skip a row.
export function usePagedList({
  fetchPage,
  loadError,
  cached = null,
  keyOf = (row) => row.id,
  onPage = () => {},
  persist = () => {},
}) {
  const items = ref(cached?.items ?? []);
  const page = ref(cached?.page ?? 0);
  const hasMore = ref(cached?.hasMore ?? true);
  const loading = ref(false);
  let generation = 0;
  let loadsStarted = 0;

  function _restart() {
    generation += 1;
    page.value = 0;
    hasMore.value = true;
    loading.value = false;
  }

  function _merge(data, loadedPage) {
    const kept = loadedPage === 1 ? [] : items.value;
    const known = new Set(kept.map(keyOf));
    items.value = [...kept, ...(data.items ?? []).filter((row) => !known.has(keyOf(row)))];
    hasMore.value = data.has_more ?? false;
    page.value = loadedPage;
  }

  // An answer or failure from before a restart belongs to a list that no longer exists.
  async function _load() {
    const current = generation;
    const nextPage = page.value + 1;
    loadsStarted += 1;
    loading.value = true;
    let data;
    try {
      data = await fetchPage({ page: nextPage, pageSize: PAGE_SIZE });
    } catch (err) {
      if (current !== generation) return;
      loading.value = false;
      throw err;
    }
    if (current !== generation) return;
    loading.value = false;
    _merge(data, nextPage);
    const followUp = onPage(data, nextPage);
    persist();
    await followUp;
  }

  async function loadNextPage() {
    if (loading.value) return;
    if (page.value > 0 && !hasMore.value) return;
    try {
      await _load();
    } catch (err) {
      if (navigator.onLine) useToastStore().show(err?.message || loadError, "error");
    }
  }

  function reset() {
    _restart();
    items.value = [];
  }

  // Keeps the rows on screen until page one arrives. Resolves to false only when this
  // reload failed; one overtaken by a later restart leaves the outcome to that restart.
  async function reload() {
    _restart();
    persist();
    try {
      await _load();
      return true;
    } catch {
      return false;
    }
  }

  // Call before a write; the result tells whether any page was loading while it ran. Such
  // a page may have been read on either side of the write.
  function watchLoads() {
    const wasLoading = loading.value;
    const seen = loadsStarted;
    return () => !wasLoading && loadsStarted === seen;
  }

  async function removeRows(matches, undisturbed) {
    items.value = items.value.filter((row) => !matches(row));
    if (!undisturbed() || page.value === 0 || hasMore.value) return reload();
    persist();
    return true;
  }

  return { items, page, hasMore, loading, loadNextPage, reset, reload, watchLoads, removeRows };
}

export async function reportReloads(reloads, markDirty) {
  const loaded = await Promise.all(reloads);
  if (loaded.every(Boolean)) return;
  markDirty();
  useToastStore().show("Changes saved, but the list could not be refreshed", "info");
}
