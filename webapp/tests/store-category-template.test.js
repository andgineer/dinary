import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { setActivePinia, createPinia } from "pinia";
import * as catalogApi from "../src/api/catalog.js";
import { useAnalyticsStore } from "../src/stores/analytics.js";
import { useCatalogStore } from "../src/stores/catalog.js";
import { useCategoryTemplateStore } from "../src/stores/categoryTemplate.js";
import { useRecurringStore } from "../src/stores/recurring.js";

beforeEach(async () => {
  await allure.epic("Category templates");
  await allure.feature("Frontend");
  await allure.story("Category template store");
});

const APPLIED = {
  active_template: "family",
  catalog_version: 5,
  category_groups: [],
  categories: [],
  events: [],
  tags: [],
  frequent_categories: [],
};

function setOnline(value) {
  Object.defineProperty(navigator, "onLine", {
    configurable: true,
    get: () => value,
  });
}

// Fire-and-forget refreshes resolve on the microtask queue; drain a
// couple of rounds so assertions see them.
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

describe("active template", () => {
  it("activeTemplate starts undefined and resolves via initActiveTemplate", async () => {
    vi.spyOn(catalogApi, "getActiveTemplate").mockResolvedValue({ active_template: "simple" });

    const store = useCategoryTemplateStore();
    expect(store.activeTemplate).toBeUndefined();

    await store.initActiveTemplate();

    expect(store.activeTemplate).toBe("simple");
  });

  it("initActiveTemplate sets activeTemplate to null when no template is active", async () => {
    vi.spyOn(catalogApi, "getActiveTemplate").mockResolvedValue({ active_template: null });

    const store = useCategoryTemplateStore();
    await store.initActiveTemplate();

    expect(store.activeTemplate).toBeNull();
  });

  it("applyTemplate updates activeTemplate and applies the returned snapshot", async () => {
    vi.spyOn(catalogApi, "applyTemplate").mockResolvedValue(APPLIED);
    const store = useCategoryTemplateStore();
    await store.applyTemplate("family");

    expect(store.activeTemplate).toBe("family");
    expect(useCatalogStore().catalogVersion).toBe(5);
  });

  it("initActiveTemplate persists the resolved template to localStorage", async () => {
    vi.spyOn(catalogApi, "getActiveTemplate").mockResolvedValue({ active_template: "simple" });

    const store = useCategoryTemplateStore();
    await store.initActiveTemplate();

    expect(localStorage.getItem("dinary:catalog:activeTemplate")).toBe('"simple"');
  });

  it("applyTemplate persists the active template to localStorage", async () => {
    vi.spyOn(catalogApi, "applyTemplate").mockResolvedValue(APPLIED);

    const store = useCategoryTemplateStore();
    await store.applyTemplate("family");

    expect(localStorage.getItem("dinary:catalog:activeTemplate")).toBe('"family"');
  });

  it("seeds activeTemplate synchronously from localStorage on store init", () => {
    localStorage.setItem("dinary:catalog:activeTemplate", '"simple"');

    const store = useCategoryTemplateStore();

    expect(store.activeTemplate).toBe("simple");
  });

  it("initActiveTemplate renders offline from cache without any network call", async () => {
    localStorage.setItem("dinary:catalog:activeTemplate", '"simple"');
    localStorage.setItem("dinary:catalog:fetchedAt", String(Date.now()));
    const spy = vi.spyOn(catalogApi, "getActiveTemplate");
    setOnline(false);

    const store = useCategoryTemplateStore();
    await store.initActiveTemplate();

    expect(store.activeTemplate).toBe("simple");
    expect(spy).not.toHaveBeenCalled();
  });

  it("initActiveTemplate skips the network when cache is fresh, even online", async () => {
    localStorage.setItem("dinary:catalog:activeTemplate", '"simple"');
    localStorage.setItem("dinary:catalog:fetchedAt", String(Date.now()));
    const spy = vi.spyOn(catalogApi, "getActiveTemplate");
    setOnline(true);

    const store = useCategoryTemplateStore();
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

    const store = useCategoryTemplateStore();
    await store.initActiveTemplate();
    await flushMicrotasks();

    expect(spy).toHaveBeenCalledTimes(1);
    expect(store.activeTemplate).toBe("family");
    expect(localStorage.getItem("dinary:catalog:activeTemplate")).toBe('"family"');
  });

  it("first launch offline: fetch fails, activeTemplate stays undefined", async () => {
    vi.spyOn(catalogApi, "getActiveTemplate").mockRejectedValue(new Error("offline"));
    setOnline(false);

    const store = useCategoryTemplateStore();
    await store.initActiveTemplate();

    expect(store.activeTemplate).toBeUndefined();
  });

  it("applyTemplate marks analytics and recurring dirty", async () => {
    vi.spyOn(catalogApi, "applyTemplate").mockResolvedValue(APPLIED);
    const store = useCategoryTemplateStore();
    await store.applyTemplate("family");
    expect(useAnalyticsStore().dirtyFlag).toBe(true);
    expect(useRecurringStore().dirtyFlag).toBe(true);
  });

  it("a failed applyTemplate changes nothing", async () => {
    vi.spyOn(catalogApi, "applyTemplate").mockRejectedValue(new Error("offline"));
    const store = useCategoryTemplateStore();
    await expect(store.applyTemplate("family")).rejects.toThrow("offline");
    expect(store.activeTemplate).toBeUndefined();
    expect(useAnalyticsStore().dirtyFlag).toBe(false);
    expect(localStorage.getItem("dinary:catalog:lastLang")).toBeNull();
  });
});

describe("templates to choose from", () => {
  const TEMPLATES = [
    { code: "simple", names: { en: "Simple", ru: "Простой" }, groups: [] },
    { code: "travel", names: { ru: "Путешествия" }, groups: [] },
  ];

  it("loads the list once and starts in the browser language", async () => {
    vi.spyOn(navigator, "language", "get").mockReturnValue("en-US");
    const list = vi.spyOn(catalogApi, "listTemplates").mockResolvedValue(TEMPLATES);
    const store = useCategoryTemplateStore();
    expect(store.availableLangs).toEqual(["ru"]);

    await store.ensureTemplates();
    await store.ensureTemplates();

    expect(list).toHaveBeenCalledOnce();
    expect(store.availableLangs).toEqual(["en", "ru"]);
    expect(store.lang).toBe("en");
  });

  it.each([["ru", "ru"], ["de", "en"]])("with %s stored it starts in %s", async (stored, lang) => {
    vi.spyOn(navigator, "language", "get").mockReturnValue("en-US");
    vi.spyOn(catalogApi, "listTemplates").mockResolvedValue(TEMPLATES);
    localStorage.setItem("dinary:catalog:lastLang", stored);
    const store = useCategoryTemplateStore();
    await store.ensureTemplates();
    expect(store.lang).toBe(lang);
  });

  it("loads the list again after a failure", async () => {
    const list = vi
      .spyOn(catalogApi, "listTemplates")
      .mockRejectedValueOnce(new Error("boom"))
      .mockResolvedValueOnce(TEMPLATES);
    const store = useCategoryTemplateStore();
    await expect(store.ensureTemplates()).rejects.toThrow("boom");
    await store.ensureTemplates();
    expect(list).toHaveBeenCalledTimes(2);
    expect(store.templates).toHaveLength(2);
  });

  it("applies in the chosen language and remembers it", async () => {
    const apply = vi.spyOn(catalogApi, "applyTemplate").mockResolvedValue(APPLIED);
    const store = useCategoryTemplateStore();
    store.lang = "en";
    await store.applyTemplate("family");
    expect(apply).toHaveBeenCalledWith("family", "en");
    expect(localStorage.getItem("dinary:catalog:lastLang")).toBe("en");
  });

  it("names the active template in the chosen language, then in Russian, then by code", async () => {
    vi.spyOn(catalogApi, "listTemplates").mockResolvedValue(TEMPLATES);
    const store = useCategoryTemplateStore();
    store.activeTemplate = "simple";
    expect(store.activeTemplateName).toBe("simple");
    await store.ensureTemplates();
    store.lang = "en";
    expect(store.activeTemplateName).toBe("Simple");
    store.activeTemplate = "travel";
    expect(store.activeTemplateName).toBe("Путешествия");
  });
});
