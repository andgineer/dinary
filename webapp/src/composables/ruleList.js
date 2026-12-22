import { localIsoDay } from "./recurringFormat.js";

const MIN_SHOWN = 3;
const WINDOW_DAYS = 7;

const OVERDUE = 0;
const CURRENT = 1;
const PAUSED = 2;

function daysFrom(now, days) {
  return localIsoDay(new Date(now.getFullYear(), now.getMonth(), now.getDate() + days));
}

function windowAround(now) {
  return { today: daysFrom(now, 0), first: daysFrom(now, -WINDOW_DAYS), last: daysFrom(now, WINDOW_DAYS) };
}

// Entries are matched to rules automatically and a match can be wrong, so a payment made
// within the window keeps the rule at its day instead of the next due date.
function recentlyPaid({ status, last, cycle_date: cycle }, window) {
  const settledCycle = status === "recorded" || status === "settled" ? cycle : null;
  return [last?.date, settledCycle].find((day) => day && day >= window.first && day <= window.last);
}

function placeOf(rule, window) {
  const { paused, next_date: next, status, cycle_date: cycle } = rule;
  if (paused) return { group: PAUSED, day: next ?? "" };
  if (next && next < window.today) return { group: OVERDUE, day: next };
  if (next && next <= window.last) return { group: CURRENT, day: next };
  // The server has not worked out the next date of a cycle that was just marked as paid.
  const marked = status === "settled" && !next ? cycle : null;
  return { group: CURRENT, day: recentlyPaid(rule, window) ?? marked ?? next ?? window.today };
}

/**
 * All rules in order (overdue, then by day, paused last) and the start of that list to show
 * first: everything overdue, paid or due within a week of `now`, and at least three rules.
 */
export function arrangeRules(rules, now) {
  const window = windowAround(now);
  const placed = rules
    .map((rule) => ({ rule, ...placeOf(rule, window) }))
    .sort((a, b) => a.group - b.group || a.day.localeCompare(b.day) || a.rule.id - b.rule.id);
  const near = placed.filter(({ group, day }) => group !== PAUSED && day <= window.last).length;
  const all = placed.map(({ rule }) => rule);
  return { all, nearest: all.slice(0, Math.max(near, MIN_SHOWN)) };
}
