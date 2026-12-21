<script setup>
import { computed } from "vue";
import { ChevronDown } from "@lucide/vue";
import { capitalize, formatDay, formatLast, formatMoney } from "../composables/recurringFormat.js";
import BreakdownPanel from "./BreakdownPanel.vue";
import PaymentHistory from "./PaymentHistory.vue";
import RuleButton from "./RuleButton.vue";

const props = defineProps({
  rule: { type: Object, required: true },
  expanded: { type: Boolean, default: false },
  // Marking a cycle as paid needs the server.
  canSettle: { type: Boolean, default: true },
});
// `settle` and `unsettle` are about the rule's current cycle.
const emit = defineEmits(["toggle", "open-rule", "settle", "unsettle"]);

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
    :class="{ 'needs-look': tone === 'warning', 'is-paused': rule.paused, 'is-expanded': expanded }"
    :data-testid="`rule-${rule.id}`"
  >
    <div class="reminder-top">
      <button
        type="button"
        class="reminder-toggle"
        data-testid="rule-toggle"
        :aria-expanded="expanded ? 'true' : 'false'"
        :aria-controls="`rule-detail-${rule.id}`"
        @click="emit('toggle')"
      >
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
        <ChevronDown class="reminder-chevron" :size="16" aria-hidden="true" />
      </button>
      <RuleButton :label="`Edit rule: ${name}`" @open="emit('open-rule')" />
    </div>
    <BreakdownPanel v-if="expanded" :id="`rule-detail-${rule.id}`" class="reminder-panel" state="ready">
      <PaymentHistory :items="rule.history" />
    </BreakdownPanel>
    <div v-if="expanded || canMarkPaid || canUndo" class="reminder-actions">
      <button
        v-if="expanded"
        type="button"
        class="reminder-action"
        data-testid="rule-edit"
        :aria-label="`Edit rule: ${name}`"
        @click="emit('open-rule')"
      >
        Edit rule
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

.reminder-top {
  display: flex;
  align-items: stretch;
}

.reminder-toggle {
  display: flex;
  flex: 1;
  min-width: 0;
  align-items: center;
  gap: 12px;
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

.reminder-chevron {
  flex-shrink: 0;
  color: var(--muted-2);
  transition: transform 0.15s ease;
}

.is-expanded .reminder-chevron {
  transform: rotate(180deg);
}

.reminder-panel {
  padding-bottom: 0.25rem;
}

.reminder-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0 20px;
  padding: 0 0.85rem;
}

.reminder-action {
  min-height: 44px;
  padding: 0;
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
</style>
