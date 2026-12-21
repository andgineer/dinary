<script setup>
import { computed } from "vue";
import { Pencil } from "@lucide/vue";
import { capitalize, formatDay, formatLast, formatMoney } from "../composables/recurringFormat.js";

const props = defineProps({
  rule: { type: Object, required: true },
  // Marking a cycle as paid needs the server.
  canSettle: { type: Boolean, default: true },
});
// `settle` and `unsettle` are about the rule's current cycle.
const emit = defineEmits(["open", "settle", "unsettle"]);

const isPayment = computed(() => props.rule.kind === "calendar");

const state = computed(() => {
  const { status, paused } = props.rule;
  if (paused) return "Paused";
  if (status === null) return "updating…";
  if (!isPayment.value) return status === "due" ? "Time to buy" : "Not needed yet";
  if (status === "recorded") return "Paid";
  return status === "settled" ? "Marked as paid" : "Not paid";
});

const tone = computed(() => {
  const { status, paused } = props.rule;
  if (paused || status === null) return "muted";
  if (status === "recorded" || status === "settled") return "ok";
  return ["missing", "due", "review"].includes(status) ? "warning" : "muted";
});

const DAY_PREFIX = { missing: "Was due", due: "Due", review: "Due", expected: "Due" };
const day = computed(() => {
  const { status, paused, cycle_date: cycle, next_date: next, amount, currency } = props.rule;
  if (paused || status === null) return null;
  const price = amount === null ? "" : ` · ${formatMoney(amount, currency)}`;
  if (isPayment.value && status in DAY_PREFIX) return `${DAY_PREFIX[status]} ${formatDay(cycle)}${price}`;
  // The server has not worked out the next cycle of one that was just marked as paid.
  return next ? `Next ${formatDay(next)}` : null;
});

const lastLine = computed(() => {
  const { status, last } = props.rule;
  if (status === null && !last) return null;
  if (!last) return "No entries";
  if (!isPayment.value) return `Last bought ${formatLast(last)}`;
  return status === "recorded" ? formatLast(last) : `Last paid ${formatLast(last)}`;
});

const name = computed(() => capitalize(props.rule.label));
const canMarkPaid = computed(() => isPayment.value && props.rule.status === "missing");
const canUndo = computed(() => isPayment.value && props.rule.status === "settled");
</script>

<template>
  <div
    class="reminder-row"
    :class="{ 'needs-look': tone === 'warning', 'is-paused': rule.paused }"
    :data-testid="`rule-${rule.id}`"
  >
    <button type="button" class="reminder-open" data-testid="rule-open" @click="emit('open')">
      <span class="reminder-main">
        <span class="reminder-line">
          <span class="reminder-name">{{ name }}</span>
          <span class="reminder-state" :class="`is-${tone}`" data-testid="rule-state">{{ state }}</span>
        </span>
        <span v-if="lastLine || day" class="reminder-line reminder-line--details">
          <span>{{ lastLine }}</span>
          <span v-if="day" data-testid="rule-day">{{ day }}</span>
        </span>
        <span v-for="entry in rule.candidates" :key="entry.expense_id" class="reminder-match">
          Possible match: {{ formatDay(entry.date) }} · {{ formatMoney(entry.amount, entry.currency) }}
        </span>
      </span>
      <Pencil class="reminder-icon" :size="15" aria-hidden="true" />
      <span class="visually-hidden">Edit rule</span>
    </button>
    <button
      v-if="canMarkPaid"
      type="button"
      class="reminder-action"
      data-testid="rule-settle"
      :disabled="!canSettle"
      :aria-label="`Mark as paid without an entry: ${name}, due ${formatDay(rule.cycle_date)}`"
      @click="emit('settle')"
    >
      Mark as paid
    </button>
    <button
      v-if="canUndo"
      type="button"
      class="reminder-action"
      data-testid="rule-unsettle"
      :disabled="!canSettle"
      :aria-label="`Undo marked as paid: ${name}, due ${formatDay(rule.cycle_date)}`"
      @click="emit('unsettle')"
    >
      Undo
    </button>
  </div>
</template>

<style scoped>
.reminder-row {
  background: var(--field);
  border: 1px solid var(--border);
  border-left: 3px solid transparent;
  border-radius: 10px;
}

.reminder-row.needs-look {
  border-left-color: var(--warning);
}

.reminder-open {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  min-height: 44px;
  padding: 0.6rem 0.85rem;
  background: none;
  border: none;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
}

.reminder-main {
  flex: 1;
  min-width: 0;
}

.reminder-line {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: 2px 12px;
}

.reminder-line--details,
.reminder-match {
  margin-top: 3px;
  font-size: 0.72rem;
  font-variant-numeric: tabular-nums;
  color: var(--muted);
}

.reminder-match {
  display: block;
}

.reminder-name {
  min-width: 0;
  font-size: 0.9375rem;
  font-weight: 600;
  overflow-wrap: anywhere;
}

.reminder-state {
  font-size: 0.75rem;
  font-weight: 600;
}

.reminder-state.is-ok {
  color: var(--success);
}

.reminder-state.is-warning {
  color: var(--warning);
}

.reminder-state.is-muted,
.is-paused .reminder-name {
  color: var(--muted);
}

.reminder-icon {
  flex-shrink: 0;
  color: var(--recurring);
}

.reminder-action {
  min-height: 44px;
  padding: 0 0.85rem;
  background: none;
  border: none;
  color: var(--recurring);
  font-size: 0.8rem;
  font-weight: 600;
  cursor: pointer;
}

.reminder-action:disabled {
  opacity: 0.5;
  cursor: default;
}

.visually-hidden {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
  white-space: nowrap;
}
</style>
