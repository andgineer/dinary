import { defineStore } from "pinia";
import { computed, ref } from "vue";
import * as catalogApi from "../api/catalog.js";
import { resolveUiLang } from "../composables/uiLang.js";
import { useAnalyticsStore } from "./analytics.js";
import { useCatalogStore } from "./catalog.js";
import { useRecurringStore } from "./recurring.js";

const LANG_KEY = "dinary:catalog:lastLang";
const NUDGE_FLAG_KEY = "dinary:catalog:nudgeActive";
const ACTIVE_TEMPLATE_KEY = "dinary:catalog:activeTemplate";

// The active template is persisted so a returning client renders the
// correct screen (onboarding vs. main app) offline, without a network
// round-trip on every launch. undefined = never resolved (must fetch
// once, online); null = resolved to "no active template" (onboarding);
// string = the active template code.
function readStoredActiveTemplate() {
  try {
    const raw = localStorage.getItem(ACTIVE_TEMPLATE_KEY);
    return raw === null ? undefined : JSON.parse(raw);
  } catch {
    return undefined;
  }
}

export const useCategoryTemplateStore = defineStore("categoryTemplate", () => {
  const catalog = useCatalogStore();

  const activeTemplate = ref(readStoredActiveTemplate());

  function _setActiveTemplate(code) {
    activeTemplate.value = code;
    try {
      localStorage.setItem(ACTIVE_TEMPLATE_KEY, JSON.stringify(code));
    } catch {
      // Quota / private mode: harmless, next launch refetches.
    }
  }

  async function _refreshActiveTemplate() {
    try {
      const resp = await catalogApi.getActiveTemplate();
      _setActiveTemplate(resp.active_template);
    } catch (e) {
      catalog.lastError = e;
    }
  }

  async function initActiveTemplate() {
    // First launch with nothing cached: we must learn the template before
    // we can choose onboarding vs. main app. Offline this fetch simply fails
    // and we render nothing — unavoidable until the first online load seeds.
    if (activeTemplate.value === undefined) {
      await _refreshActiveTemplate();
      return;
    }
    // A cached value lets us render immediately and offline. The active
    // template only ever changes through applyTemplate() in this app, so
    // we don't poll it per launch — a daily background refresh (shared
    // with the catalog TTL) is enough to pick up a switch made elsewhere.
    if (navigator.onLine && catalog.isStale()) void _refreshActiveTemplate();
  }

  // ----- templates to choose from -----------------------------------------

  const templates = ref([]);
  const templatesLoaded = ref(false);
  const lang = ref("ru");
  const availableLangs = computed(() => Object.keys(templates.value[0]?.names ?? { ru: "" }));

  async function ensureTemplates() {
    if (templatesLoaded.value) return;
    templates.value = await catalogApi.listTemplates();
    templatesLoaded.value = true;
    const stored = localStorage.getItem(LANG_KEY);
    lang.value = availableLangs.value.includes(stored)
      ? stored
      : resolveUiLang(availableLangs.value);
  }

  const activeTemplateName = computed(() => {
    const tpl = templates.value.find((t) => t.code === activeTemplate.value);
    if (!tpl) return activeTemplate.value ?? "";
    return tpl.names?.[lang.value] ?? tpl.names?.ru ?? tpl.code;
  });

  async function applyTemplate(code) {
    const appliedLang = lang.value;
    const resp = await catalogApi.applyTemplate(code, appliedLang);
    _setActiveTemplate(resp.active_template);
    catalog.replaceSnapshot(resp);
    useAnalyticsStore().markDirty();
    useRecurringStore().markDirty();
    localStorage.setItem(LANG_KEY, appliedLang);
  }

  // ----- switch sheet and the out-of-set nudge banner ---------------------

  const switchOpen = ref(false);

  function openSwitch() {
    switchOpen.value = true;
  }

  function closeSwitch() {
    switchOpen.value = false;
  }

  const showSetNudge = ref(localStorage.getItem(NUDGE_FLAG_KEY) === "1");

  function setSetNudge(active) {
    showSetNudge.value = active;
    if (active) {
      localStorage.setItem(NUDGE_FLAG_KEY, "1");
    } else {
      localStorage.removeItem(NUDGE_FLAG_KEY);
    }
  }

  return {
    activeTemplate,
    activeTemplateName,
    initActiveTemplate,
    templates,
    lang,
    availableLangs,
    ensureTemplates,
    applyTemplate,
    switchOpen,
    openSwitch,
    closeSwitch,
    showSetNudge,
    setSetNudge,
  };
});
