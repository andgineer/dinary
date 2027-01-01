import { defineStore } from "pinia";
import { computed, ref } from "vue";
import * as catalogApi from "../api/catalog.js";
import { useToastStore } from "./toast.js";
import { useAnalyticsStore } from "./analytics.js";
import { useRecurringStore } from "./recurring.js";
import * as selectors from "./catalog/selectors.js";

const SNAPSHOT_CACHE_KEY = "dinary:catalog:v1";
const DEFAULTS_CACHE_KEY = "dinary:defaults:v1";
const FETCHED_KEY = "dinary:catalog:fetchedAt";
const CATALOG_TTL_MS = 24 * 60 * 60 * 1000;

function _normalizeSnapshot(snapshot) {
  const { catalog_version, category_groups, categories, events, tags, frequent_categories } =
    snapshot ?? {};
  return {
    catalog_version,
    category_groups: category_groups ?? [],
    categories: categories ?? [],
    events: events ?? [],
    tags: tags ?? [],
    frequent_categories: frequent_categories ?? [],
  };
}

const EMPTY_SNAPSHOT = _normalizeSnapshot(null);

function readStoredDefaults() {
  try {
    const raw = localStorage.getItem(DEFAULTS_CACHE_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

function readCachedSnapshot() {
  try {
    const raw = localStorage.getItem(SNAPSHOT_CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed.catalog_version !== "number") return null;
    if (!Array.isArray(parsed.frequent_categories)) return null;
    return parsed;
  } catch {
    return null;
  }
}

function writeCachedSnapshot(snapshot) {
  try {
    localStorage.setItem(SNAPSHOT_CACHE_KEY, JSON.stringify(_normalizeSnapshot(snapshot)));
  } catch {
    // Quota / private mode: harmless, next load will refetch.
  }
}

export const useCatalogStore = defineStore("catalog", () => {
  const snapshot = ref(readCachedSnapshot());
  const lastError = ref(null);
  const _defaults = ref(readStoredDefaults());
  const catalogFetchedAt = ref(Number(localStorage.getItem(FETCHED_KEY)) || null);

  // ----- local-patch helpers ----------------------------------------------
  //
  // Each mutation already knows the new state it requested, so it patches
  // snapshot.value directly and just takes catalog_version from the response.

  function _setCatalogVersion(version) {
    if (!snapshot.value) return;
    snapshot.value = { ...snapshot.value, catalog_version: version };
    writeCachedSnapshot(snapshot.value);
  }

  function _patchCategory(code, patch) {
    if (!snapshot.value) return;
    snapshot.value = {
      ...snapshot.value,
      categories: snapshot.value.categories.map((c) => (c.code === code ? { ...c, ...patch } : c)),
    };
  }

  function _upsertCategory(category) {
    if (!snapshot.value) return;
    const categories = snapshot.value.categories.filter((c) => c.id !== category.id);
    categories.push(category);
    snapshot.value = { ...snapshot.value, categories };
  }

  async function activateCategory(code) {
    const resp = await catalogApi.activateCategory(code);
    _upsertCategory(resp.category);
    _setCatalogVersion(resp.catalog_version);
    // Activation can assign a group to a category, moving its expenses into that group's trend.
    useAnalyticsStore().markDirty();
    return resp;
  }

  async function unhideCategory(code) {
    const resp = await catalogApi.unhideCategory(code);
    _patchCategory(code, { is_hidden: false });
    _setCatalogVersion(resp.catalog_version);
    return resp;
  }

  async function hideCategory(code) {
    const resp = await catalogApi.hideCategory(code);
    _patchCategory(code, { is_hidden: true });
    _setCatalogVersion(resp.catalog_version);
    return resp;
  }

  async function renameCategory(code, name) {
    const resp = await catalogApi.renameCategory(code, name);
    _patchCategory(code, { name });
    _setCatalogVersion(resp.catalog_version);
    useAnalyticsStore().markDirty();
    useRecurringStore().markDirty();
    return resp;
  }

  async function moveCategory(code, groupCode) {
    const resp = await catalogApi.moveCategory(code, groupCode);
    const group = snapshot.value?.category_groups.find((g) => g.code === groupCode);
    if (group) _patchCategory(code, { group_id: group.id, group: group.name });
    _setCatalogVersion(resp.catalog_version);
    useAnalyticsStore().markDirty();
    return resp;
  }

  async function createCategory(name, groupCode) {
    const resp = await catalogApi.createCategory(name, groupCode);
    _upsertCategory(resp.category);
    _setCatalogVersion(resp.catalog_version);
    return resp;
  }

  function _stampFresh() {
    const now = Date.now();
    catalogFetchedAt.value = now;
    localStorage.setItem(FETCHED_KEY, String(now));
  }

  function replaceSnapshot(rawSnapshot) {
    if (!rawSnapshot) return;
    snapshot.value = _normalizeSnapshot(rawSnapshot);
    writeCachedSnapshot(snapshot.value);
    _stampFresh();
  }

  function applyFrequentCategories(list) {
    if (!snapshot.value || !Array.isArray(list)) return;
    snapshot.value = { ...snapshot.value, frequent_categories: list };
    writeCachedSnapshot(snapshot.value);
  }

  async function load() {
    lastError.value = null;
    try {
      const cur = snapshot.value;
      const result = await catalogApi.fetchCatalog({
        ifVersion: typeof cur?.catalog_version === "number" ? cur.catalog_version : undefined,
      });
      if (result instanceof catalogApi.NotModified) {
        _stampFresh();
        return snapshot.value;
      }
      replaceSnapshot(result);
      return snapshot.value;
    } catch (e) {
      lastError.value = e;
      useToastStore().show(e?.message || "Failed to load catalog", "error");
      return snapshot.value;
    }
  }

  function isStale() {
    const at = catalogFetchedAt.value;
    return !at || Date.now() - at > CATALOG_TTL_MS;
  }

  async function loadIfNeeded() {
    if (snapshot.value && !isStale()) {
      return snapshot.value;
    }
    return load();
  }

  // ----- getters ---------------------------------------------------------

  const current = computed(() => snapshot.value ?? EMPTY_SNAPSHOT);
  const select = (selector) => (...args) => selector(current.value, ...args);

  const catalogVersion = computed(() => current.value.catalog_version ?? -1);
  const groups = computed(() => current.value.category_groups.filter(selectors.isActive));
  const tags = computed(() => current.value.tags.filter(selectors.isActive));
  const inactiveTags = computed(() => current.value.tags.filter((t) => !selectors.isActive(t)));
  const visibleCategories = computed(() => selectors.visibleCategories(current.value));
  const frequentCategories = computed(() => selectors.frequentCategories(current.value));
  const findVisibleCategory = select(selectors.findVisibleCategory);

  function visibleCategoryByCode(code) {
    return visibleCategories.value.find((c) => c.code === code) ?? null;
  }

  function defaultCategoryForGroup(groupId) {
    const id = _defaults.value?.default_category_ids?.[String(groupId)];
    return findVisibleCategory(id)?.group_id === Number(groupId) ? id : null;
  }

  const defaultGroupId = computed(() => _defaults.value?.default_group_id ?? null);

  function applyExpenseDefaults({ default_group_id, default_category_ids }) {
    if (default_group_id == null && !default_category_ids) return;
    const d = {
      default_group_id: default_group_id ?? null,
      default_category_ids: default_category_ids ?? {},
    };
    _defaults.value = d;
    try {
      localStorage.setItem(DEFAULTS_CACHE_KEY, JSON.stringify(d));
    } catch {
      // quota / private mode — harmless
    }
  }

  // ----- mutating actions ------------------------------------------------

  const _ENTRY_KEYS = { group: "category_groups", event: "events", tag: "tags" };

  const _ENTRY_COMPARATORS = {
    category_groups: (a, b) => a.sort_order - b.sort_order || a.id - b.id,
    events: (a, b) => a.date_from.localeCompare(b.date_from) || a.name.localeCompare(b.name),
    tags: (a, b) => a.id - b.id,
  };

  function _patchEntry(kind, id, patch) {
    if (!snapshot.value) return;
    const key = _ENTRY_KEYS[kind];
    snapshot.value = {
      ...snapshot.value,
      [key]: snapshot.value[key].map((x) => (x.id === id ? { ...x, ...patch } : x)),
    };
  }

  function _removeEntry(kind, id) {
    if (!snapshot.value) return;
    const key = _ENTRY_KEYS[kind];
    snapshot.value = { ...snapshot.value, [key]: snapshot.value[key].filter((x) => x.id !== id) };
  }

  function _upsertEntry(kind, item) {
    if (!snapshot.value) return;
    const key = _ENTRY_KEYS[kind];
    const list = snapshot.value[key].filter((x) => x.id !== item.id);
    list.push(item);
    list.sort(_ENTRY_COMPARATORS[key]);
    snapshot.value = { ...snapshot.value, [key]: list };
  }

  async function reactivate(kind, id) {
    return patch(kind, id, { is_active: true });
  }

  async function deactivate(kind, id) {
    return patch(kind, id, { is_active: false });
  }

  async function remove(kind, id) {
    const fn = {
      group: catalogApi.adminDeleteGroup,
      event: catalogApi.adminDeleteEvent,
      tag: catalogApi.adminDeleteTag,
    }[kind];
    if (!fn) throw new Error(`Unknown kind: ${kind}`);
    const resp = await fn(id);
    if (resp.delete_status === "hard") {
      _removeEntry(kind, id);
    } else {
      _patchEntry(kind, id, { is_active: false });
    }
    _setCatalogVersion(resp.catalog_version);
    useAnalyticsStore().markDirty();
    return resp;
  }

  async function add(kind, body) {
    const fn = {
      group: catalogApi.adminAddGroup,
      event: catalogApi.adminAddEvent,
      tag: catalogApi.adminAddTag,
    }[kind];
    if (!fn) throw new Error(`Unknown kind: ${kind}`);
    const resp = await fn(body);
    _upsertEntry(kind, resp[kind]);
    _setCatalogVersion(resp.catalog_version);
    useAnalyticsStore().markDirty();
    return resp;
  }

  async function patch(kind, id, body) {
    const fn = {
      group: catalogApi.adminPatchGroup,
      event: catalogApi.adminPatchEvent,
      tag: catalogApi.adminPatchTag,
    }[kind];
    if (!fn) throw new Error(`Unknown kind: ${kind}`);
    const resp = await fn(id, body);
    _patchEntry(kind, id, body);
    _setCatalogVersion(resp.catalog_version);
    useAnalyticsStore().markDirty();
    return resp;
  }

  return {
    snapshot,
    lastError,
    catalogVersion,
    groups,
    tags,
    inactiveTags,
    visibleCategories,
    visibleCategoryByCode,
    frequentCategories,
    findVisibleCategory,
    findCategoryById: select(selectors.findCategoryById),
    searchCategories: select(selectors.searchCategories),
    findEventById: select(selectors.findEventById),
    activeEventsLast: select(selectors.activeEventsLast),
    inactiveEventsLast: select(selectors.inactiveEventsLast),
    autoAttachEventsOn: select(selectors.autoAttachEventsOn),
    defaultCategoryForGroup,
    defaultGroupId,
    applyExpenseDefaults,
    applyFrequentCategories,
    catalogFetchedAt,
    isStale,
    load,
    loadIfNeeded,
    replaceSnapshot,
    reactivate,
    deactivate,
    remove,
    add,
    patch,
    activateCategory,
    unhideCategory,
    hideCategory,
    renameCategory,
    moveCategory,
    createCategory,
  };
});
