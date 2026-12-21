<script setup>
import { computed } from "vue";
import { ChevronDown } from "@lucide/vue";
import {
  capitalize,
  formatDay,
  formatLast,
  formatMoney,
  formatMonth,
  formatPeriod,
  formatTotals,
  localIsoDay,
} from "../composables/recurringFormat.js";
import BreakdownPanel from "./BreakdownPanel.vue";
import BreakdownRow from "./BreakdownRow.vue";

const props = defineProps({
  row: { type: Object, required: true },
  asOf: { type: String, required: true },
  expanded: { type: Boolean, default: false },
  // Marking a cycle as paid needs the server.
  canSettle: { type: Boolean, default: true },
});
// `open-rule` carries an expectation: a suggestion to confirm or a rule to edit.
// `settle` and `unsettle` carry a reminder's cycle that the user paid without an entry.
const emit = defineEmits(["toggle", "open-rule", "settle", "unsettle"]);

const isPlainRecorded = computed(
  () =>
    props.row.status === "recorded" &&
    props.row.discrepancy === "none" &&
    props.row.current.count === 1,
);

const noEntry = computed(() =>
  props.asOf.slice(0, 7) === localIsoDay().slice(0, 7)
    ? "No entry this month"
    : `No entry in ${formatMonth(props.asOf)}`,
);

const summary = computed(() => {
  if (isPlainRecorded.value) return "Recorded";
  if (props.row.status === "settled" && props.row.current.count === 0) return "Marked as paid";
  if (props.row.current.count > 0) return formatPeriod(props.row.current);
  const due = props.row.expectations.find((e) => e.status === "due");
  if (props.row.status === "due" && due) return `Due ${formatDay(due.due_date)}`;
  return props.row.status === "missing" ? noEntry.value : "No entry yet";
});

// Figures (a count with totals, a date with totals) take the number font; prose does not.
const summaryIsFigure = computed(() => !isPlainRecorded.value && props.row.current.count > 0);
const lastLineIsFigure = computed(() => isPlainRecorded.value && Boolean(props.row.last));

const lastLine = computed(() => {
  const { last } = props.row;
  if (isPlainRecorded.value || !last) return formatLast(last);
  const totals = props.row.current.count === 0 ? ` · ${formatTotals(last.totals)}` : "";
  return `Last recorded ${formatDay(last.date)}${totals}`;
});

const comparison = computed(() => {
  if (props.row.discrepancy === "none" || props.row.current.count === 0) return null;
  const { previous_to_date: previous } = props.row;
  return `By ${formatDay(previous.through)} · ${formatPeriod(previous)}`;
});

const unmatched = computed(() => props.row.expectations.filter((e) => e.status !== "recorded"));
const matched = computed(() => props.row.expectations.filter((e) => e.status === "recorded"));

// The one entry of a plain recorded row is already on the collapsed line.
const collapsedEntryId = computed(() =>
  isPlainRecorded.value && props.row.entries.length === 1 ? props.row.entries[0].expense_id : null,
);
const isOnCollapsedLine = (expectation) =>
  collapsedEntryId.value !== null && expectation.entry?.expense_id === collapsedEntryId.value;
const fullMatches = computed(() => matched.value.filter((e) => !isOnCollapsedLine(e)));
const shortMatches = computed(() => matched.value.filter(isOnCollapsedLine));

const otherEntries = computed(() => {
  const placed = new Set([collapsedEntryId.value]);
  for (const expectation of props.row.expectations) {
    if (expectation.entry) placed.add(expectation.entry.expense_id);
    for (const candidate of expectation.candidates) placed.add(candidate.expense_id);
  }
  return props.row.entries.filter((entry) => !placed.has(entry.expense_id));
});

const otherHeading = computed(() =>
  props.asOf.slice(0, 7) === localIsoDay().slice(0, 7)
    ? "Other entries this month"
    : `Other entries in ${formatMonth(props.asOf)}`,
);

function expectationKey(expectation) {
  return expectation.suggestion_id ?? `rule-${expectation.rule_id}`;
}

function sameText(a, b) {
  return (a ?? "").trim().toLowerCase() === (b ?? "").trim().toLowerCase();
}

// An expectation's name is worth showing only when the row title does not already say it.
function ownName(expectation) {
  return sameText(expectation.label, props.row.title) ? null : capitalize(expectation.label);
}

function expectedAmount({ amount, currency }) {
  return amount === null ? "any amount" : formatMoney(amount, currency);
}

function statusLine(expectation) {
  const day = formatDay(expectation.due_date);
  const nothingThisMonth = props.row.current.count === 0;
  if (expectation.status === "missing") return nothingThisMonth ? day : `No entry · ${day}`;
  if (expectation.status === "due") return summary.value === `Due ${day}` ? "Expected amount" : `Due ${day}`;
  if (expectation.status === "review") {
    return `${day} · check the possible match${expectation.candidates.length === 1 ? "" : "es"}`;
  }
  if (expectation.status === "settled") {
    return summary.value === "Marked as paid" ? day : `Marked as paid · ${day}`;
  }
  return day;
}

function actionLabel(expectation) {
  return expectation.rule_id === null ? "Make this a rule" : "Edit reminder";
}

const canMarkPaid = (expectation) => expectation.rule_id !== null && expectation.status === "missing";
const canUndoPaid = (expectation) => expectation.rule_id !== null && expectation.status === "settled";

function sameLast(a, b) {
  if (!a || !b) return !a && !b;
  return a.date === b.date && formatTotals(a.totals) === formatTotals(b.totals);
}

// With nothing this month the collapsed line already gives the last entry with its amount.
function lastRecorded(expectation) {
  if (props.row.current.count === 0 && sameLast(expectation.last, props.row.last)) return null;
  return expectation.last ? `Last recorded ${formatLast(expectation.last)}` : "No entries";
}

const samePeriod = (a, b) => a.count === b.count && formatTotals(a.totals) === formatTotals(b.totals);

const previousLines = computed(() => {
  const { previous_to_date: toDate, previous_full: full } = props.row;
  const through = formatDay(toDate.through);
  const equal = samePeriod(toDate, full);
  if (comparison.value) {
    return [equal ? `No more payments after ${through}` : `Whole month · ${formatPeriod(full)}`];
  }
  if (equal) return [capitalize(formatPeriod(full))];
  return [`By ${through} · ${formatPeriod(toDate)}`, `Whole month · ${formatPeriod(full)}`];
});
</script>

<template>
  <div
    class="payment-row"
    :class="{
      'is-expanded': expanded,
      'needs-look': ['worth_checking', 'review'].includes(row.discrepancy),
    }"
    :data-testid="`payment-${row.id}`"
  >
    <button
      type="button"
      class="payment-toggle"
      :aria-expanded="expanded ? 'true' : 'false'"
      :aria-controls="`payment-detail-${row.id}`"
      @click="emit('toggle')"
    >
      <span class="payment-main">
        <span class="payment-head">
          <span class="payment-name">{{ capitalize(row.title) }}</span>
          <span class="payment-summary" :class="{ 'is-num': summaryIsFigure }">{{ summary }}</span>
        </span>
        <span class="payment-line" :class="{ 'is-num': lastLineIsFigure }">{{ lastLine }}</span>
        <span v-if="comparison" class="payment-line" data-testid="payment-comparison">{{ comparison }}</span>
      </span>
      <ChevronDown class="payment-chevron" :size="16" aria-hidden="true" />
    </button>

    <BreakdownPanel v-if="expanded" :id="`payment-detail-${row.id}`" state="ready">
      <div
        v-for="item in shortMatches"
        :key="expectationKey(item)"
        class="detail-block"
        data-testid="detail-recorded-short"
      >
        <span v-if="ownName(item)" class="detail-name">{{ ownName(item) }}</span>
        <div class="expectation-actions">
          <button
            type="button"
            class="expectation-action"
            data-testid="expectation-action"
            :aria-label="`${actionLabel(item)}: ${capitalize(item.label)}`"
            @click="emit('open-rule', item)"
          >
            {{ actionLabel(item) }}
          </button>
        </div>
      </div>

      <div v-if="unmatched.length" class="detail-block" data-testid="detail-unmatched">
        <span class="detail-heading">Expected</span>
        <div v-for="item in unmatched" :key="expectationKey(item)" class="expectation">
          <BreakdownRow
            :label="statusLine(item)"
            :sublabel="ownName(item)"
            :amount="expectedAmount(item)"
          />
          <p v-if="lastRecorded(item)" class="detail-note" data-testid="expectation-last">
            {{ lastRecorded(item) }}
          </p>
          <p v-for="entry in item.candidates" :key="entry.expense_id" class="detail-note">
            Possible match: {{ formatDay(entry.date) }} · {{ formatMoney(entry.amount, entry.currency) }}
          </p>
          <div class="expectation-actions">
            <button
              type="button"
              class="expectation-action"
              data-testid="expectation-action"
              :aria-label="`${actionLabel(item)}: ${capitalize(item.label)}`"
              @click="emit('open-rule', item)"
            >
              {{ actionLabel(item) }}
            </button>
            <button
              v-if="canMarkPaid(item)"
              type="button"
              class="expectation-action"
              data-testid="expectation-settle"
              :disabled="!canSettle"
              :aria-label="`Mark as paid without an entry, stop reminding about this payment: ${capitalize(item.label)}, expected ${formatDay(item.due_date)}`"
              @click="emit('settle', item)"
            >
              Mark as paid
            </button>
            <button
              v-if="canUndoPaid(item)"
              type="button"
              class="expectation-action"
              data-testid="expectation-unsettle"
              :disabled="!canSettle"
              :aria-label="`Undo marked as paid, remind again: ${capitalize(item.label)}, expected ${formatDay(item.due_date)}`"
              @click="emit('unsettle', item)"
            >
              Undo
            </button>
          </div>
        </div>
      </div>

      <div v-if="fullMatches.length" class="detail-block" data-testid="detail-matched">
        <span class="detail-heading">Recorded</span>
        <div v-for="item in fullMatches" :key="expectationKey(item)" class="expectation">
          <BreakdownRow
            :label="formatDay(item.entry.date)"
            :sublabel="ownName(item) ?? (item.entry.label && capitalize(item.entry.label))"
            :amount="formatMoney(item.entry.amount, item.entry.currency)"
          />
          <button
            type="button"
            class="expectation-action"
            data-testid="expectation-action"
            :aria-label="`${actionLabel(item)}: ${capitalize(item.label)}`"
            @click="emit('open-rule', item)"
          >
            {{ actionLabel(item) }}
          </button>
        </div>
      </div>

      <div v-if="otherEntries.length" class="detail-block" data-testid="detail-entries">
        <span class="detail-heading">{{ otherHeading }}</span>
        <BreakdownRow
          v-for="entry in otherEntries"
          :key="entry.expense_id"
          :label="formatDay(entry.date)"
          :sublabel="entry.label && capitalize(entry.label)"
          :amount="formatMoney(entry.amount, entry.currency)"
        />
      </div>

      <div class="detail-block" data-testid="detail-previous">
        <span class="detail-heading">{{ formatMonth(row.previous_full.month) }}</span>
        <p v-for="line in previousLines" :key="line" class="detail-note">{{ line }}</p>
      </div>
    </BreakdownPanel>
  </div>
</template>

<style scoped>
.is-num {
  font-family: var(--font-num);
}

.payment-row {
  background: var(--field);
  border: 1px solid var(--border);
  border-left: 3px solid transparent;
  border-radius: 10px;
}

.payment-row.needs-look {
  border-left-color: var(--warning);
}

.payment-toggle {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  min-height: 44px;
  padding: 0.7rem 0.85rem;
  background: none;
  border: none;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
}

.payment-main {
  flex: 1;
  min-width: 0;
}

.payment-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: 2px 12px;
}

.payment-name {
  min-width: 0;
  font-size: 0.9375rem;
  font-weight: 600;
  overflow-wrap: anywhere;
}

.payment-summary {
  font-size: 0.75rem;
  color: var(--text);
}

.payment-line {
  display: block;
  margin-top: 3px;
  font-size: 0.72rem;
  color: var(--muted);
}

.payment-chevron {
  flex-shrink: 0;
  color: var(--muted-2);
  transition: transform 0.15s ease;
}

.is-expanded .payment-chevron {
  transform: rotate(180deg);
}

.detail-block {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.detail-heading {
  font-size: 0.625rem;
  font-weight: 700;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--muted);
}

.detail-name {
  font-size: 0.85rem;
  color: var(--text);
}

.detail-note {
  font-variant-numeric: tabular-nums;
  font-size: 0.72rem;
  color: var(--muted);
}

.expectation-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0 20px;
}

.expectation-action {
  min-height: 44px;
  padding: 0;
  background: none;
  border: none;
  color: var(--recurring);
  font-size: 0.8rem;
  font-weight: 600;
  cursor: pointer;
}

.expectation-action:disabled {
  opacity: 0.5;
  cursor: default;
}
</style>
