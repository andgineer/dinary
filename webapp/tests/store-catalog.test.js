import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { setActivePinia, createPinia } from "pinia";
import { useCatalogStore } from "../src/stores/catalog.js";
import * as catalogApi from "../src/api/catalog.js";
import { useRecurringStore } from "../src/stores/recurring.js";
import { useAnalyticsStore } from "../src/stores/analytics.js";

beforeEach(async () => {
  await allure.epic("Catalog");
  await allure.feature("Frontend");
  await allure.story("Catalog store");
});

const SAMPLE = {
  catalog_version: 1,
  category_groups: [
    { id: 1, name: "food", is_active: true },
    { id: 2, name: "trips", is_active: false },
  ],
  categories: [
    { id: 10, group_id: 1, name: "cafe", is_active: true },
    { id: 11, group_id: 1, name: "snack", is_active: false },
    { id: 12, group_id: 2, name: "hotel", is_active: true },
  ],
  events: [
    {
      id: 100,
      name: "trip-april",
      date_from: "2026-04-01",
      date_to: "2026-04-10",
      auto_attach_enabled: true,
      is_active: true,
    },
    {
      id: 101,
      name: "umbrella",
      date_from: "2026-01-01",
      date_to: "2026-12-31",
      auto_attach_enabled: true,
      is_active: true,
    },
    {
      id: 102,
      name: "old",
      date_from: "2024-01-01",
      date_to: "2024-12-31",
      auto_attach_enabled: false,
      is_active: false,
    },
  ],
  tags: [
    { id: 200, name: "vacation", is_active: true },
    { id: 201, name: "old-tag", is_active: false },
  ],
  frequent_categories: [{ id: 10, name: "cafe" }],
};

function setOnline(value) {
  Object.defineProperty(navigator, "onLine", {
    configurable: true,
    get: () => value,
  });
}

// fake-indexeddb aside, fire-and-forget refreshes resolve on the
// microtask queue; drain a couple of rounds so assertions see them.
async function flushMicrotasks() {
  await Promise.resolve();
  await Promise.resolve();
}

beforeEach(() => {
  setActivePinia(createPinia());
  localStorage.clear();
});

afterEach(() => {
  vi.restoreAllMocks();
  setOnline(true);
});

describe("catalog store: load + caching", () => {
  it("load() fetches and stores the snapshot, persisting to localStorage", async () => {
    vi.spyOn(catalogApi, "fetchCatalog").mockResolvedValueOnce({ ...SAMPLE });

    const store = useCatalogStore();
    await store.load();

    expect(store.catalogVersion).toBe(1);
    expect(store.groups).toHaveLength(1);
    expect(store.groups[0].name).toBe("food");
    const cached = JSON.parse(localStorage.getItem("dinary:catalog:v1"));
    expect(cached.catalog_version).toBe(1);
    expect(cached.new_id).toBeUndefined();
  });

  it("load() sends If-None-Match using cached catalog_version", async () => {
    const spy = vi.spyOn(catalogApi, "fetchCatalog").mockResolvedValueOnce(new catalogApi.NotModified());
    localStorage.setItem(
      "dinary:catalog:v1",
      JSON.stringify(SAMPLE),
    );

    const store = useCatalogStore();
    await store.load();

    expect(spy).toHaveBeenCalledWith({ ifVersion: 1 });
  });

  it("load() stamps catalogFetchedAt on 304", async () => {
    vi.spyOn(catalogApi, "fetchCatalog").mockResolvedValueOnce(new catalogApi.NotModified());
    localStorage.setItem("dinary:catalog:v1", JSON.stringify(SAMPLE));

    const store = useCatalogStore();
    expect(store.catalogFetchedAt).toBeNull();
    await store.load();

    expect(store.catalogFetchedAt).toBeGreaterThan(0);
    expect(localStorage.getItem("dinary:catalog:fetchedAt")).toBeTruthy();
  });

  it("load() stamps catalogFetchedAt on new data", async () => {
    vi.spyOn(catalogApi, "fetchCatalog").mockResolvedValueOnce({ ...SAMPLE });

    const store = useCatalogStore();
    await store.load();

    expect(store.catalogFetchedAt).toBeGreaterThan(0);
  });

  it("load() captures errors in lastError and keeps cached snapshot", async () => {
    localStorage.setItem("dinary:catalog:v1", JSON.stringify(SAMPLE));
    vi.spyOn(catalogApi, "fetchCatalog").mockRejectedValueOnce(new Error("boom"));

    const store = useCatalogStore();
    await store.load();

    expect(store.lastError?.message).toBe("boom");
    expect(store.catalogVersion).toBe(1);
  });

  it("strips admin envelope fields when caching", () => {
    const store = useCatalogStore();
    store.replaceSnapshot({
      ...SAMPLE,
      new_id: 99,
      status: "added",
      delete_status: "soft",
      usage_count: 3,
    });
    const cached = JSON.parse(localStorage.getItem("dinary:catalog:v1"));
    expect(cached.new_id).toBeUndefined();
    expect(cached.status).toBeUndefined();
    expect(cached.delete_status).toBeUndefined();
    expect(cached.usage_count).toBeUndefined();
    expect(cached.catalog_version).toBe(1);
  });
});

describe("catalog store: getters", () => {
  beforeEach(() => {
    const store = useCatalogStore();
    store.replaceSnapshot(SAMPLE);
  });

  it("groups returns only active groups", () => {
    const store = useCatalogStore();
    expect(store.groups.map((g) => g.id)).toEqual([1]);
  });

  it("findVisibleCategory ignores inactive, hidden and unknown categories", () => {
    const store = useCatalogStore();
    expect(store.findVisibleCategory("10")?.name).toBe("cafe");
    expect(store.findVisibleCategory(11)).toBeNull();
    expect(store.findVisibleCategory(999)).toBeNull();
    store.replaceSnapshot({
      ...SAMPLE,
      categories: [{ id: 10, group_id: 1, name: "cafe", is_active: true, is_hidden: true }],
    });
    expect(store.findVisibleCategory(10)).toBeNull();
  });

  it("findCategoryById resolves both active and inactive categories", () => {
    const store = useCatalogStore();
    expect(store.findCategoryById(11)?.name).toBe("snack");
    expect(store.findCategoryById(999)).toBeNull();
  });

  it("findGroupByName / findCategoryByName are case-insensitive", () => {
    const store = useCatalogStore();
    expect(store.findGroupByName("FOOD")?.id).toBe(1);
    expect(store.findCategoryByName("CAFE", { groupId: 1 })?.id).toBe(10);
    expect(store.findCategoryByName("snack")?.id).toBe(11);
  });

  it("events(anchor) filters to ±30d window, hides inactive by default", () => {
    const store = useCatalogStore();
    const evs = store.events(new Date("2026-04-15T00:00:00Z"));
    const ids = evs.map((e) => e.id).sort();
    expect(ids).toContain(100);
    expect(ids).toContain(101);
    expect(ids).not.toContain(102);
  });

  it("autoAttachEventsOn returns the most-specific (shortest range) first", () => {
    const store = useCatalogStore();
    const evs = store.autoAttachEventsOn(new Date("2026-04-05T00:00:00Z"));
    expect(evs[0].id).toBe(100);
    expect(evs[1].id).toBe(101);
  });

  it("tags / inactiveTags partition by is_active", () => {
    const store = useCatalogStore();
    expect(store.tags.map((t) => t.id)).toEqual([200]);
    expect(store.inactiveTags.map((t) => t.id)).toEqual([201]);
  });
});

describe("catalog store: admin actions", () => {
  it("add('group', body) calls adminAddGroup and upserts the resolved group", async () => {
    const newGroup = { id: 3, code: "new", name: "new", sort_order: 5, is_active: true, removable: true };
    vi.spyOn(catalogApi, "adminAddGroup").mockResolvedValue({
      catalog_version: 2,
      status: "created",
      group: newGroup,
    });

    const store = useCatalogStore();
    store.replaceSnapshot(SAMPLE);
    await store.add("group", { name: "new" });

    expect(store.catalogVersion).toBe(2);
    expect(store.snapshot.category_groups.some((g) => g.id === 3)).toBe(true);
  });

  it("reactivate / deactivate / remove call the matching API", async () => {
    const patchEvent = vi
      .spyOn(catalogApi, "adminPatchEvent")
      .mockResolvedValue({ catalog_version: 4 });
    const del = vi
      .spyOn(catalogApi, "adminDeleteTag")
      .mockResolvedValue({ catalog_version: 5, delete_status: "hard", usage_count: 0 });

    const store = useCatalogStore();
    store.replaceSnapshot(SAMPLE);
    await store.reactivate("event", 100);
    await store.deactivate("event", 100);
    await store.remove("tag", 201);

    expect(patchEvent).toHaveBeenCalledWith(100, { is_active: true });
    expect(patchEvent).toHaveBeenCalledWith(100, { is_active: false });
    expect(del).toHaveBeenCalledWith(201);
    expect(store.catalogVersion).toBe(5);
  });

  it("rejects unknown kinds", async () => {
    const store = useCatalogStore();
    await expect(store.add("nope", {})).rejects.toThrow(/Unknown kind/);
  });
});

describe("catalog store: catalog mutations mark analytics dirty", () => {
  const NEW_EVENT = { id: 150, name: "new-trip", date_from: "2026-06-01", date_to: "2026-06-05", auto_attach_enabled: true, is_active: true };
  const NEW_TAG = { id: 250, name: "new-tag", is_active: true };
  const NEW_GROUP = { id: 3, name: "new-group", is_active: true };

  function mockAdminApi() {
    vi.spyOn(catalogApi, "adminAddEvent").mockResolvedValue({ catalog_version: 2, event: NEW_EVENT });
    vi.spyOn(catalogApi, "adminPatchEvent").mockResolvedValue({ catalog_version: 3 });
    vi.spyOn(catalogApi, "adminDeleteEvent").mockResolvedValue({ catalog_version: 4, delete_status: "hard" });
    vi.spyOn(catalogApi, "adminAddTag").mockResolvedValue({ catalog_version: 2, tag: NEW_TAG });
    vi.spyOn(catalogApi, "adminPatchTag").mockResolvedValue({ catalog_version: 3 });
    vi.spyOn(catalogApi, "adminDeleteTag").mockResolvedValue({ catalog_version: 4, delete_status: "hard" });
    vi.spyOn(catalogApi, "adminAddGroup").mockResolvedValue({ catalog_version: 2, group: NEW_GROUP });
    vi.spyOn(catalogApi, "adminPatchGroup").mockResolvedValue({ catalog_version: 3 });
    vi.spyOn(catalogApi, "adminDeleteGroup").mockResolvedValue({ catalog_version: 4, delete_status: "soft" });
  }

  it.each([
    ["add event", (store) => store.add("event", { name: "new-trip" })],
    ["patch event", (store) => store.patch("event", 100, { name: "renamed" })],
    ["remove event", (store) => store.remove("event", 100)],
    ["add tag", (store) => store.add("tag", { name: "new-tag" })],
    ["patch tag", (store) => store.patch("tag", 200, { name: "renamed" })],
    ["deactivate tag", (store) => store.deactivate("tag", 200)],
    ["remove tag", (store) => store.remove("tag", 200)],
    ["add group", (store) => store.add("group", { name: "new-group" })],
    ["patch group", (store) => store.patch("group", 1, { name: "renamed" })],
    ["remove group", (store) => store.remove("group", 1)],
  ])("%s marks analytics dirty", async (_name, action) => {
    mockAdminApi();
    const store = useCatalogStore();
    store.replaceSnapshot(SAMPLE);
    await action(store);
    expect(useAnalyticsStore().dirtyFlag).toBe(true);
  });

  it("applyTemplate marks analytics and recurring dirty", async () => {
    vi.spyOn(catalogApi, "applyTemplate").mockResolvedValue({
      active_template: "family",
      catalog_version: 5,
      category_groups: [],
      categories: [],
      events: [],
      tags: [],
      frequent_categories: [],
    });
    const store = useCatalogStore();
    store.replaceSnapshot(SAMPLE);
    await store.applyTemplate("family", "ru");
    expect(useAnalyticsStore().dirtyFlag).toBe(true);
    expect(useRecurringStore().dirtyFlag).toBe(true);
  });

  it("moveCategory marks analytics dirty", async () => {
    vi.spyOn(catalogApi, "moveCategory").mockResolvedValue({ catalog_version: 6 });
    const store = useCatalogStore();
    store.replaceSnapshot(SAMPLE);
    await store.moveCategory("cafe", "trips");
    expect(useAnalyticsStore().dirtyFlag).toBe(true);
  });

  it("activateCategory marks analytics dirty", async () => {
    vi.spyOn(catalogApi, "activateCategory").mockResolvedValue({
      catalog_version: 6,
      category: { id: 11, group_id: 1, name: "snack", is_active: true },
    });
    const store = useCatalogStore();
    store.replaceSnapshot(SAMPLE);
    await store.activateCategory("snack");
    expect(useAnalyticsStore().dirtyFlag).toBe(true);
  });

  it("renameCategory marks analytics and recurring dirty", async () => {
    vi.spyOn(catalogApi, "renameCategory").mockResolvedValue({ catalog_version: 6 });
    const store = useCatalogStore();
    store.replaceSnapshot(SAMPLE);
    await store.renameCategory("cafe", "coffee");
    expect(useAnalyticsStore().dirtyFlag).toBe(true);
    expect(useRecurringStore().dirtyFlag).toBe(true);
  });

  it.each([
    ["hideCategory", "hideCategory", (store) => store.hideCategory("cafe")],
    ["unhideCategory", "unhideCategory", (store) => store.unhideCategory("cafe")],
  ])("%s leaves analytics clean", async (_name, apiFn, action) => {
    vi.spyOn(catalogApi, apiFn).mockResolvedValue({ catalog_version: 6 });
    const store = useCatalogStore();
    store.replaceSnapshot(SAMPLE);
    await action(store);
    expect(useAnalyticsStore().dirtyFlag).toBe(false);
  });

  it.each([
    ["patch tag", "adminPatchTag", (store) => store.patch("tag", 200, { name: "renamed" })],
    ["applyTemplate", "applyTemplate", (store) => store.applyTemplate("family", "ru")],
    ["moveCategory", "moveCategory", (store) => store.moveCategory("cafe", "trips")],
    ["renameCategory", "renameCategory", (store) => store.renameCategory("cafe", "coffee")],
  ])("a failed %s leaves analytics clean", async (_name, apiFn, action) => {
    vi.spyOn(catalogApi, apiFn).mockRejectedValue(new Error("offline"));
    const store = useCatalogStore();
    store.replaceSnapshot(SAMPLE);
    await expect(action(store)).rejects.toThrow("offline");
    expect(useAnalyticsStore().dirtyFlag).toBe(false);
  });
});

describe("catalog store: applyExpenseDefaults / defaultGroupId / defaultCategoryForGroup", () => {
  it("returns null for both before any defaults are applied", () => {
    const store = useCatalogStore();
    expect(store.defaultGroupId).toBeNull();
    expect(store.defaultCategoryForGroup(1)).toBeNull();
  });

  it("applyExpenseDefaults sets defaultGroupId and defaultCategoryForGroup", () => {
    const store = useCatalogStore();
    store.replaceSnapshot(SAMPLE);
    store.applyExpenseDefaults({ default_group_id: 1, default_category_ids: { "1": 10, "2": 12 } });
    expect(store.defaultGroupId).toBe(1);
    expect(store.defaultCategoryForGroup(1)).toBe(10);
    expect(store.defaultCategoryForGroup(2)).toBe(12);
    expect(store.defaultCategoryForGroup(99)).toBeNull();
  });

  it("persists defaults to localStorage under dinary:defaults:v1", () => {
    const store = useCatalogStore();
    store.applyExpenseDefaults({ default_group_id: 2, default_category_ids: { "2": 12 } });
    const cached = JSON.parse(localStorage.getItem("dinary:defaults:v1"));
    expect(cached.default_group_id).toBe(2);
    expect(cached.default_category_ids["2"]).toBe(12);
  });

  it("reads defaults from localStorage on store init", () => {
    localStorage.setItem(
      "dinary:defaults:v1",
      JSON.stringify({ default_group_id: 2, default_category_ids: { "2": 12 } }),
    );
    localStorage.setItem("dinary:catalog:v1", JSON.stringify(SAMPLE));
    const store = useCatalogStore();
    expect(store.defaultGroupId).toBe(2);
    expect(store.defaultCategoryForGroup(2)).toBe(12);
  });

  it.each([
    ["hidden", { is_hidden: true }],
    ["inactive", { is_active: false }],
    ["moved to another group", { group_id: 2 }],
  ])("has no default category for a group when it is %s", (_name, change) => {
    const store = useCatalogStore();
    store.replaceSnapshot({
      ...SAMPLE,
      categories: SAMPLE.categories.map((c) => (c.id === 10 ? { ...c, ...change } : c)),
    });
    store.applyExpenseDefaults({ default_group_id: 1, default_category_ids: { "1": 10 } });
    expect(store.defaultCategoryForGroup(1)).toBeNull();
  });

  it("the default group is independent of the catalog snapshot", () => {
    const store = useCatalogStore();
    store.replaceSnapshot(SAMPLE);
    expect(store.defaultGroupId).toBeNull();
    store.applyExpenseDefaults({ default_group_id: 1, default_category_ids: { "1": 10 } });
    expect(store.defaultGroupId).toBe(1);
  });
});

describe("catalog store: frequent categories", () => {
  const WITH_CODES = {
    ...SAMPLE,
    categories: SAMPLE.categories.map((c) => ({ ...c, code: c.name })),
    frequent_categories: [
      { id: 12, name: "hotel" },
      { id: 10, name: "cafe" },
    ],
  };

  it("drops a category hidden since it was ranked and brings it back when shown again", async () => {
    vi.spyOn(catalogApi, "hideCategory").mockResolvedValue({ catalog_version: 2 });
    vi.spyOn(catalogApi, "unhideCategory").mockResolvedValue({ catalog_version: 3 });
    const store = useCatalogStore();
    store.replaceSnapshot(WITH_CODES);

    await store.hideCategory("hotel");
    expect(store.frequentCategories).toEqual([{ id: 10, name: "cafe" }]);

    await store.unhideCategory("hotel");
    expect(store.frequentCategories.map((c) => c.id)).toEqual([12, 10]);
  });

  it("shows the new name of a renamed category", async () => {
    vi.spyOn(catalogApi, "renameCategory").mockResolvedValue({ catalog_version: 2 });
    const store = useCatalogStore();
    store.replaceSnapshot(WITH_CODES);

    await store.renameCategory("cafe", "coffee");

    expect(store.frequentCategories).toEqual([
      { id: 12, name: "hotel" },
      { id: 10, name: "coffee" },
    ]);
  });

  it("drops inactive and unknown categories from a list sent with a saved expense", () => {
    const store = useCatalogStore();
    store.replaceSnapshot(SAMPLE);
    store.applyFrequentCategories([
      { id: 11, name: "snack" },
      { id: 999, name: "gone" },
      { id: 12, name: "hotel" },
    ]);
    expect(store.frequentCategories).toEqual([{ id: 12, name: "hotel" }]);
  });
});

describe("catalog store: loadIfNeeded TTL", () => {
  it("skips fetch when snapshot is fresh (within TTL)", async () => {
    const spy = vi.spyOn(catalogApi, "fetchCatalog");
    localStorage.setItem("dinary:catalog:v1", JSON.stringify(SAMPLE));
    localStorage.setItem("dinary:catalog:fetchedAt", String(Date.now()));

    const store = useCatalogStore();
    await store.loadIfNeeded();

    expect(spy).not.toHaveBeenCalled();
    expect(store.catalogVersion).toBe(1);
  });

  it("fetches when TTL is expired", async () => {
    const spy = vi.spyOn(catalogApi, "fetchCatalog").mockResolvedValueOnce({ ...SAMPLE, catalog_version: 2 });
    localStorage.setItem("dinary:catalog:v1", JSON.stringify(SAMPLE));
    localStorage.setItem("dinary:catalog:fetchedAt", String(Date.now() - 25 * 60 * 60 * 1000));

    const store = useCatalogStore();
    await store.loadIfNeeded();

    expect(spy).toHaveBeenCalledOnce();
    expect(store.catalogVersion).toBe(2);
  });

  it("fetches when no fetchedAt recorded (first run)", async () => {
    const spy = vi.spyOn(catalogApi, "fetchCatalog").mockResolvedValueOnce({ ...SAMPLE });

    const store = useCatalogStore();
    await store.loadIfNeeded();

    expect(spy).toHaveBeenCalledOnce();
  });

  it("stamps fetchedAt after loadIfNeeded fetches", async () => {
    vi.spyOn(catalogApi, "fetchCatalog").mockResolvedValueOnce({ ...SAMPLE });

    const store = useCatalogStore();
    await store.loadIfNeeded();

    expect(store.catalogFetchedAt).toBeGreaterThan(0);
  });
});

describe("catalog store: category templates", () => {
  it("activeTemplate starts undefined and resolves via initActiveTemplate", async () => {
    vi.spyOn(catalogApi, "getActiveTemplate").mockResolvedValue({ active_template: "simple" });

    const store = useCatalogStore();
    expect(store.activeTemplate).toBeUndefined();

    await store.initActiveTemplate();

    expect(store.activeTemplate).toBe("simple");
    await expect(store.templateReady).resolves.toBeUndefined();
  });

  it("initActiveTemplate sets activeTemplate to null when no template is active", async () => {
    vi.spyOn(catalogApi, "getActiveTemplate").mockResolvedValue({ active_template: null });

    const store = useCatalogStore();
    await store.initActiveTemplate();

    expect(store.activeTemplate).toBeNull();
  });

  it("applyTemplate updates activeTemplate and applies the returned snapshot", async () => {
    vi.spyOn(catalogApi, "applyTemplate").mockResolvedValue({
      active_template: "family",
      catalog_version: 5,
      category_groups: [],
      categories: [],
      events: [],
      tags: [],
      frequent_categories: [],
    });
    vi.spyOn(catalogApi, "getActiveTemplate").mockResolvedValue({ active_template: "family" });

    const store = useCatalogStore();
    await store.applyTemplate("family", "ru");

    expect(store.activeTemplate).toBe("family");
    expect(store.catalogVersion).toBe(5);
  });

  it("initActiveTemplate persists the resolved template to localStorage", async () => {
    vi.spyOn(catalogApi, "getActiveTemplate").mockResolvedValue({ active_template: "simple" });

    const store = useCatalogStore();
    await store.initActiveTemplate();

    expect(localStorage.getItem("dinary:catalog:activeTemplate")).toBe('"simple"');
  });

  it("applyTemplate persists the active template to localStorage", async () => {
    vi.spyOn(catalogApi, "applyTemplate").mockResolvedValue({
      active_template: "family",
      catalog_version: 5,
      category_groups: [],
      categories: [],
      events: [],
      tags: [],
      frequent_categories: [],
    });

    const store = useCatalogStore();
    await store.applyTemplate("family", "ru");

    expect(localStorage.getItem("dinary:catalog:activeTemplate")).toBe('"family"');
  });

  it("seeds activeTemplate synchronously from localStorage on store init", () => {
    localStorage.setItem("dinary:catalog:activeTemplate", '"simple"');

    const store = useCatalogStore();

    expect(store.activeTemplate).toBe("simple");
  });

  it("initActiveTemplate renders offline from cache without any network call", async () => {
    localStorage.setItem("dinary:catalog:activeTemplate", '"simple"');
    localStorage.setItem("dinary:catalog:fetchedAt", String(Date.now()));
    const spy = vi.spyOn(catalogApi, "getActiveTemplate");
    setOnline(false);

    const store = useCatalogStore();
    await store.initActiveTemplate();

    expect(store.activeTemplate).toBe("simple");
    expect(spy).not.toHaveBeenCalled();
    await expect(store.templateReady).resolves.toBeUndefined();
  });

  it("initActiveTemplate skips the network when cache is fresh, even online", async () => {
    localStorage.setItem("dinary:catalog:activeTemplate", '"simple"');
    localStorage.setItem("dinary:catalog:fetchedAt", String(Date.now()));
    const spy = vi.spyOn(catalogApi, "getActiveTemplate");
    setOnline(true);

    const store = useCatalogStore();
    await store.initActiveTemplate();
    await flushMicrotasks();

    expect(spy).not.toHaveBeenCalled();
  });

  it("initActiveTemplate refreshes a stale cached template in the background", async () => {
    localStorage.setItem("dinary:catalog:activeTemplate", '"simple"');
    localStorage.setItem(
      "dinary:catalog:fetchedAt",
      String(Date.now() - 25 * 60 * 60 * 1000),
    );
    const spy = vi
      .spyOn(catalogApi, "getActiveTemplate")
      .mockResolvedValue({ active_template: "family" });
    setOnline(true);

    const store = useCatalogStore();
    await store.initActiveTemplate();
    await flushMicrotasks();

    expect(spy).toHaveBeenCalledTimes(1);
    expect(store.activeTemplate).toBe("family");
    expect(localStorage.getItem("dinary:catalog:activeTemplate")).toBe('"family"');
  });

  it("first launch offline: fetch fails, activeTemplate stays undefined, ready resolves", async () => {
    vi.spyOn(catalogApi, "getActiveTemplate").mockRejectedValue(new Error("offline"));
    setOnline(false);

    const store = useCatalogStore();
    await store.initActiveTemplate();

    expect(store.activeTemplate).toBeUndefined();
    await expect(store.templateReady).resolves.toBeUndefined();
  });
});

describe("catalog store: visible categories", () => {
  const VISIBLE_SAMPLE = {
    catalog_version: 3,
    category_groups: [{ id: 1, code: "food", name: "Food", sort_order: 1, is_active: true, removable: true }],
    categories: [
      { id: 10, code: "apple", name: "Apple", group: "Food", group_id: 1, is_active: true, is_hidden: false, is_retired: false, removable: true },
      { id: 11, code: "apricot", name: "Apricot", group: "Food", group_id: 1, is_active: false, is_hidden: false, is_retired: false, removable: true },
      { id: 12, code: "appletini", name: "Appletini", group: "Food", group_id: 1, is_active: false, is_hidden: false, is_retired: true, removable: true },
      { id: 13, code: "hidden-cat", name: "Hidden Cat", group: "Food", group_id: 1, is_active: true, is_hidden: true, is_retired: false, removable: true },
    ],
    events: [],
    tags: [],
    frequent_categories: [],
  };

  it("visibleCategories returns active, non-hidden categories with group info", () => {
    const store = useCatalogStore();
    store.replaceSnapshot(VISIBLE_SAMPLE);

    expect(store.visibleCategories.map((c) => c.code)).toEqual(["apple"]);
    expect(store.visibleCategoryByCode("apple")?.group_name).toBe("Food");
    expect(store.visibleCategoryByCode("missing")).toBeNull();
  });

  it("searchCategories drops retired rows and sorts active-first then by name", () => {
    const store = useCatalogStore();
    store.replaceSnapshot(VISIBLE_SAMPLE);

    expect(store.searchCategories("ap").map((c) => c.code)).toEqual(["apple", "apricot"]);
    expect(store.searchCategories("  ")).toEqual([]);
  });

  it("activateCategory upserts the resolved category and bumps catalog_version", async () => {
    vi.spyOn(catalogApi, "activateCategory").mockResolvedValue({
      catalog_version: 4,
      category: {
        id: 11,
        code: "apricot",
        name: "Apricot",
        group: "Food",
        group_id: 1,
        is_active: true,
        is_hidden: false,
        is_retired: false,
        removable: true,
      },
    });

    const store = useCatalogStore();
    store.replaceSnapshot(VISIBLE_SAMPLE);
    await store.activateCategory("apricot");

    expect(store.catalogVersion).toBe(4);
    expect(store.visibleCategories.map((c) => c.code)).toContain("apricot");
  });
});
