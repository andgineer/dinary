import { localIsoDay } from "../src/composables/recurringFormat.js";

export const EMPTY_QUEUE = { pending: 0, sleeping: 0, in_progress: 0, poisoned: 0 };

export const rsd = (amount) => [{ amount, currency: "RSD" }];

export function makeScreen(overrides = {}) {
  return {
    as_of: localIsoDay(),
    refreshed_at: new Date().toISOString(),
    refresh_pending: false,
    stale: false,
    receipts_queue: { ...EMPTY_QUEUE },
    payments: [],
    worth_checking: [],
    next_shopping: [],
    also_consider: [],
    discover_more: [],
    rules: [],
    hidden: [],
    ...overrides,
  };
}

export function makeRule(overrides = {}) {
  return {
    id: 1,
    client_rule_id: "rule-uuid",
    kind: "interval",
    label: "Coffee",
    paused: false,
    currency: null,
    amount: null,
    amount_low: null,
    amount_high: null,
    day_of_month: null,
    every_months: null,
    interval_days: 10,
    remind_offset_days: 0,
    start_date: "2026-12-05",
    source_expense_id: 123,
    matches: { name: "coffee", category_name: "Drinks" },
    status: "expected",
    cycle_date: null,
    next_date: "2026-12-15",
    last: { date: "2026-12-05", totals: rsd(900) },
    history: [{ date: "2026-12-05", totals: rsd(900) }],
    candidates: [],
    ...overrides,
  };
}

export function makePaymentRule(overrides = {}) {
  return makeRule({
    kind: "calendar",
    label: "Internet",
    currency: "RSD",
    amount: 3600,
    day_of_month: 8,
    every_months: 1,
    interval_days: null,
    status: "missing",
    cycle_date: "2026-12-08",
    next_date: "2026-12-08",
    last: { date: "2026-11-08", totals: rsd(3600) },
    history: [
      { date: "2026-11-08", totals: rsd(3600) },
      { date: "2026-10-09", totals: rsd(3500) },
    ],
    ...overrides,
  });
}

export function makeExpectation(overrides = {}) {
  return {
    suggestion_id: "calendar-5",
    label: "internet",
    status: "recorded",
    due_date: "2026-12-08",
    amount: 3600,
    currency: "RSD",
    last: { date: "2026-12-08", totals: rsd(3600) },
    history: [
      { date: "2026-12-08", totals: rsd(3600) },
      { date: "2026-11-08", totals: rsd(3500) },
    ],
    entry: { expense_id: 5, date: "2026-12-08", label: null, amount: 3600, currency: "RSD" },
    candidates: [],
    ...overrides,
  };
}

export function makePayment(overrides = {}) {
  return {
    id: "internet",
    title: "Internet",
    status: "recorded",
    discrepancy: "none",
    last: { date: "2026-12-08", totals: rsd(3600) },
    current: { count: 1, totals: rsd(3600) },
    previous_to_date: { through: "2026-11-15", count: 1, totals: rsd(3600) },
    previous_full: { month: "2026-11", count: 1, totals: rsd(3600) },
    entries: [{ expense_id: 5, date: "2026-12-08", label: null, amount: 3600, currency: "RSD" }],
    expectations: [makeExpectation()],
    category_id: 2,
    category_name: "Internet",
    ...overrides,
  };
}

export function makeSupply(overrides = {}) {
  return {
    suggestion_id: "interval-52",
    kind: "supply",
    label: "milk",
    last: { date: "2026-12-14", totals: rsd(180) },
    history: [{ date: "2026-12-14", totals: rsd(180) }],
    category_id: 1,
    category_name: "Groceries",
    ...overrides,
  };
}

export function makePrefill(overrides = {}) {
  return {
    expense: {
      id: 5,
      client_expense_id: "client-5",
      date: "2026-12-08",
      label: null,
      amount: 3600,
      currency: "RSD",
      category_id: 2,
      category_name: "Internet",
    },
    existing_rule: null,
    separate_proposal: null,
    proposal: {
      kind: "calendar",
      label: "Internet",
      currency: "RSD",
      amount: 3600,
      amount_low: 3000,
      amount_high: 4320,
      day_of_month: 8,
      every_months: 1,
      interval_days: 30,
      remind_offset_days: 0,
    },
    missing: [],
    ...overrides,
  };
}

export function httpError(status, message = `HTTP ${status}`) {
  return Object.assign(new Error(message), { status });
}

/** Text of every node, separated by spaces, with the no-break spaces of amounts shown as plain ones. */
export function plainText(wrapper) {
  const walker = document.createTreeWalker(wrapper.element, NodeFilter.SHOW_TEXT);
  const parts = [];
  while (walker.nextNode()) parts.push(walker.currentNode.textContent);
  return parts.join(" ").replaceAll("\u00a0", " ").replace(/\s+/g, " ").trim();
}
