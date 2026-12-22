import { defineStore } from "pinia";
import { computed, ref } from "vue";
import * as api from "../api/recurring.js";
import { localIsoDay } from "../composables/recurringFormat.js";
import { useStaleCache } from "../composables/useStaleCache.js";
import { useLastSavedStore } from "./lastSaved.js";

const SAVE_FAILED = "Couldn't save the reminder. Try again.";
const LISTS = [
  "payments",
  "worth_checking",
  "next_shopping",
  "also_consider",
  "discover_more",
  "rules",
  "hidden",
];

const SUGGESTIONS = LISTS.filter((list) => list !== "rules" && list !== "hidden");

/** Give one cycle of a payment rule a new status, also when the server is still working it out. */
function withCycleStatus(screen, { ruleId, dueDate, status, last, history }) {
  const rules = screen.rules.map((rule) => {
    if (rule.id !== ruleId || rule.paused) return rule;
    if (rule.status === null) return { ...rule, status, cycle_date: dueDate, last, history };
    return rule.cycle_date === dueDate ? { ...rule, status } : rule;
  });
  return { ...screen, rules };
}

function withoutSuggestion(screen, suggestionId) {
  const others = (items) => items.filter((item) => item.suggestion_id !== suggestionId);
  const next = { ...screen };
  for (const list of SUGGESTIONS) {
    next[list] = screen[list]
      .map((item) => (item.expectations ? { ...item, expectations: others(item.expectations) } : item))
      .filter((item) => (item.expectations ? item.expectations.length > 0 : item.suggestion_id !== suggestionId));
  }
  return next;
}

// A cache written by another version of the app, or a foreign answer, is not shown.
function isScreen(data) {
  return LISTS.every((list) => Array.isArray(data?.[list])) && data.receipts_queue != null;
}

const OLD_DATA_KEYS = ["dinary:recurring:v2"];

export const useRecurringStore = defineStore("recurring", () => {
  for (const key of OLD_DATA_KEYS) localStorage.removeItem(key);
  const cache = useStaleCache({
    dirtyKey: "dinary:recurring:dirty",
    fetchedKey: "dinary:recurring:fetchedAt",
    dataKey: "dinary:recurring:v3",
  });
  const { dirtyFlag, lastFetchedAt } = cache;
  const cached = cache.readCache();
  const screen = ref(isScreen(cached) ? cached : null);
  const loading = ref(false);
  // Counts changes made on this device, so that an open screen reloads even when already dirty.
  const changes = ref(0);
  let inFlight = null;
  // Cycles marked on this device. The server's lists show them only after its refresh, so
  // they are laid over every answer that still reports a change not yet reflected.
  const cycleMarks = new Map();
  let markGeneration = 0;

  const rules = computed(() => screen.value?.rules ?? []);
  const refreshPending = computed(() => screen.value?.refresh_pending ?? false);
  const hidden = computed(() => screen.value?.hidden ?? []);
  // Only the user's own payment rules are certain enough to flag the tab.
  const hasMissedPayment = computed(() =>
    rules.value.some((rule) => rule.kind === "calendar" && rule.status === "missing"),
  );

  function markDirty() {
    changes.value += 1;
    cache.markDirty();
  }

  // The lists are made for one day, so yesterday's copy is stale before its TTL ends.
  function isStale() {
    return screen.value === null || cache.isStale() || localIsoDay(new Date(lastFetchedAt.value)) !== localIsoDay();
  }

  async function fetchScreen() {
    loading.value = true;
    try {
      const fetchToken = cache.beginFetch();
      const marksSeen = markGeneration;
      let data = await api.fetchRecurring();
      if (!isScreen(data)) throw new Error("Unexpected answer from the server");
      for (const [key, mark] of cycleMarks) {
        if (!data.refresh_pending && mark.generation <= marksSeen) cycleMarks.delete(key);
        else data = withCycleStatus(data, mark);
      }
      screen.value = data;
      cache.writeCache(data);
      cache.stampFresh(fetchToken);
      const queue = data.receipts_queue;
      if (
        data.refresh_pending ||
        data.stale ||
        queue.pending > 0 ||
        queue.in_progress > 0 ||
        queue.sleeping > 0
      ) {
        cache.markDirty();
      }
    } finally {
      loading.value = false;
    }
  }

  function load() {
    inFlight ??= fetchScreen().finally(() => {
      inFlight = null;
    });
    return inFlight;
  }

  async function loadIfNeeded() {
    if (isStale()) await load();
  }

  function setScreen(next) {
    screen.value = next;
    cache.writeCache(next);
  }

  function setRules(next) {
    if (screen.value) setScreen({ ...screen.value, rules: next });
  }

  function keepRule(rule) {
    const others = rules.value.filter((known) => known.id !== rule.id);
    setRules([...others, rule]);
    return rule;
  }

  function dropRule(id) {
    setRules(rules.value.filter((rule) => rule.id !== id));
  }

  // A request that failed on the way back may still have been applied, so a failure counts too.
  async function changeRules(action) {
    try {
      return await action();
    } finally {
      markDirty();
      useLastSavedStore().requestCheck();
    }
  }

  async function changeRule(id, request) {
    return changeRules(async () => {
      try {
        return keepRule((await request()).rule);
      } catch (err) {
        if (err?.status === 404) dropRule(id);
        throw err;
      }
    });
  }

  const updateRule = (id, body) => changeRule(id, () => api.putRule(id, body));
  const pauseRule = (id) => changeRule(id, () => api.pauseRule(id));
  const resumeRule = (id) => changeRule(id, () => api.resumeRule(id));

  async function changeCycle(ruleId, dueDate, request, status) {
    const { last = null, history = null } = rules.value.find((rule) => rule.id === ruleId) ?? {};
    const changed = await changeRule(ruleId, () => request(ruleId, dueDate));
    markGeneration += 1;
    const mark = { ruleId, dueDate, status, last, history, generation: markGeneration };
    cycleMarks.set(`${ruleId}|${dueDate}`, mark);
    if (screen.value) setScreen(withCycleStatus(screen.value, mark));
    return changed;
  }

  /** The user paid this cycle without a matching entry: stop reminding about it. */
  const settleCycle = (ruleId, dueDate) => changeCycle(ruleId, dueDate, api.settleCycle, "settled");
  const unsettleCycle = (ruleId, dueDate) =>
    changeCycle(ruleId, dueDate, api.unsettleCycle, "missing");

  /** Never suggest the product again. It leaves the lists at once, before the server's refresh. */
  async function hideProduct(suggestionId) {
    const item = (await api.hideProduct(suggestionId)).hidden;
    if (screen.value) {
      const others = hidden.value.filter((known) => known.id !== item.id);
      setScreen({ ...withoutSuggestion(screen.value, suggestionId), hidden: [...others, item] });
    }
    markDirty();
    return item;
  }

  /** Let the product be suggested again. It returns with the next lists. */
  async function showProduct(id) {
    try {
      await api.showProduct(id);
    } catch (err) {
      if (err?.status !== 404) throw err;
    }
    if (screen.value) {
      setScreen({ ...screen.value, hidden: hidden.value.filter((item) => item.id !== id) });
    }
    markDirty();
  }

  async function postNewRule(ids, body) {
    try {
      const { rule, adjusted = [] } = await api.postRule({ ...ids, ...body });
      // A separate reminder narrows the ranges of the ones it was split from.
      adjusted.forEach(keepRule);
      return { rule: keepRule(rule) };
    } catch (err) {
      if (err?.status !== 409) throw err;
      return { conflict: err };
    }
  }

  // The expense got a reminder elsewhere: the error carries it so the sheet can open it instead.
  function existingReminder(rules, ruleId) {
    const existing = rules.find((rule) => rule.id === ruleId);
    if (!existing) return new Error(SAVE_FAILED);
    keepRule(existing);
    const err = new Error("This expense already has a reminder");
    err.existingRule = existing;
    return err;
  }

  // `renewId` gives a fresh client_rule_id when the one in use belongs to a rule deleted elsewhere.
  // `source` is the expense_id, and `separate` when the expense already fits another reminder.
  async function createRule({ client_rule_id, ...source }, body, renewId = () => crypto.randomUUID()) {
    return changeRules(async () => {
      const first = await postNewRule({ client_rule_id, ...source }, body);
      if (first.rule) return first.rule;
      const current = await api.fetchRecurring();
      const ownerId = first.conflict.detail?.rule_id;
      if (ownerId != null) throw existingReminder(current.rules, ownerId);
      // An earlier attempt got through without its answer, and the form has changed since.
      const saved = current.rules.find((rule) => rule.client_rule_id === client_rule_id);
      if (saved) return keepRule((await api.putRule(saved.id, body)).rule);
      const second = await postNewRule({ client_rule_id: renewId(), ...source }, body);
      if (second.rule) return second.rule;
      const secondOwnerId = second.conflict.detail?.rule_id;
      if (secondOwnerId == null) throw new Error(SAVE_FAILED);
      throw existingReminder((await api.fetchRecurring()).rules, secondOwnerId);
    });
  }

  async function deleteRule(id) {
    return changeRules(async () => {
      try {
        await api.deleteRule(id);
      } catch (err) {
        if (err?.status !== 404) throw err;
      }
      dropRule(id);
    });
  }

  return {
    screen,
    rules,
    hidden,
    refreshPending,
    hasMissedPayment,
    loading,
    changes,
    dirtyFlag,
    lastFetchedAt,
    isStale,
    markDirty,
    load,
    loadIfNeeded,
    createRule,
    updateRule,
    pauseRule,
    resumeRule,
    deleteRule,
    settleCycle,
    unsettleCycle,
    hideProduct,
    showProduct,
  };
});
