import { defineStore } from "pinia";
import { computed, ref } from "vue";
import * as api from "../api/recurring.js";
import { localIsoDay } from "../composables/recurringFormat.js";
import { useStaleCache } from "../composables/useStaleCache.js";
import { useLastSavedStore } from "./lastSaved.js";

const SAVE_FAILED = "Couldn't save the reminder. Try again.";
const LISTS = ["payments", "worth_checking", "next_shopping", "also_consider", "discover_more", "rules"];

// Most urgent first, as the server orders them.
const URGENCY = ["missing", "due", "review", "expected", "recorded", "settled", "paused"];
const NEEDS_ATTENTION = new Set(["missing", "due", "review"]);

const compareText = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
// Expectations follow their due dates and rows their ids.
const byUrgency = (a, b) =>
  URGENCY.indexOf(a.status) - URGENCY.indexOf(b.status) ||
  compareText(a.due_date ?? a.id, b.due_date ?? b.id);

function isMissedRulePayment(expectation) {
  return expectation.rule_id !== null && expectation.status === "missing";
}

/** Give one cycle of a reminder a new status and move its row where the server would put it. */
function withCycleStatus(screen, ruleId, dueDate, status) {
  const isCycle = (item) => item.rule_id === ruleId && item.due_date === dueDate;
  const rows = [...screen.payments, ...screen.worth_checking].map((row) => {
    if (!row.expectations.some(isCycle)) return row;
    const expectations = row.expectations
      .map((item) => (isCycle(item) ? { ...item, status } : item))
      .sort(byUrgency);
    const statuses = new Set(expectations.map((item) => item.status));
    let { discrepancy } = row;
    if (statuses.has("missing") || statuses.has("due")) discrepancy = "worth_checking";
    else if (statuses.has("review")) discrepancy = "review";
    else if (discrepancy === "worth_checking" || discrepancy === "review") discrepancy = "none";
    return { ...row, expectations, status: expectations[0].status, discrepancy };
  });
  rows.sort(byUrgency);
  const isWorthChecking = (row) => NEEDS_ATTENTION.has(row.status) && row.current.count === 0;
  return {
    ...screen,
    payments: rows.filter((row) => !isWorthChecking(row)),
    worth_checking: rows.filter(isWorthChecking),
  };
}

// A cache written by another version of the app, or a foreign answer, is not shown.
function isScreen(data) {
  return LISTS.every((list) => Array.isArray(data?.[list])) && data.receipts_queue != null;
}

export const useRecurringStore = defineStore("recurring", () => {
  const cache = useStaleCache({
    dirtyKey: "dinary:recurring:dirty",
    fetchedKey: "dinary:recurring:fetchedAt",
    dataKey: "dinary:recurring:v1",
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
  // Only the user's own payment reminders are certain enough to flag the tab.
  const hasMissedPayment = computed(() =>
    [...(screen.value?.payments ?? []), ...(screen.value?.worth_checking ?? [])].some((row) =>
      row.expectations.some(isMissedRulePayment),
    ),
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
        else data = withCycleStatus(data, mark.ruleId, mark.dueDate, mark.status);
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

  function setRules(next) {
    if (!screen.value) return;
    screen.value = { ...screen.value, rules: next };
    cache.writeCache(screen.value);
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

  function patchCycle(ruleId, dueDate, status) {
    markGeneration += 1;
    cycleMarks.set(`${ruleId}|${dueDate}`, { ruleId, dueDate, status, generation: markGeneration });
    if (!screen.value) return;
    screen.value = withCycleStatus(screen.value, ruleId, dueDate, status);
    cache.writeCache(screen.value);
  }

  async function changeCycle(ruleId, dueDate, request, status) {
    return changeRule(ruleId, async () => {
      const result = await request(ruleId, dueDate);
      patchCycle(ruleId, dueDate, status);
      return result;
    });
  }

  /** The user paid this cycle without a matching entry: stop reminding about it. */
  const settleCycle = (ruleId, dueDate) => changeCycle(ruleId, dueDate, api.settleCycle, "settled");
  const unsettleCycle = (ruleId, dueDate) =>
    changeCycle(ruleId, dueDate, api.unsettleCycle, "missing");

  async function postNewRule(ids, body) {
    try {
      return { rule: keepRule((await api.postRule({ ...ids, ...body })).rule) };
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
  async function createRule({ client_rule_id, expense_id }, body, renewId = () => crypto.randomUUID()) {
    return changeRules(async () => {
      const first = await postNewRule({ client_rule_id, expense_id }, body);
      if (first.rule) return first.rule;
      const current = await api.fetchRecurring();
      const ownerId = first.conflict.detail?.rule_id;
      if (ownerId != null) throw existingReminder(current.rules, ownerId);
      // An earlier attempt got through without its answer, and the form has changed since.
      const saved = current.rules.find((rule) => rule.client_rule_id === client_rule_id);
      if (saved) return keepRule((await api.putRule(saved.id, body)).rule);
      const second = await postNewRule({ client_rule_id: renewId(), expense_id }, body);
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
  };
});
