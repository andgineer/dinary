<script setup>
import { computed, ref, watch } from "vue";
import { Eye, EyeOff, Power, Trash2 } from "@lucide/vue";
import { fetchPrefill } from "../api/recurring.js";
import {
  EARLIEST_REMINDER_DAYS,
  LATEST_REMINDER_DAYS,
  LABEL_MAX,
  bodyFromForm,
  effectiveAmountMode,
  formFromExpense,
  formFromProposal,
  formFromRule,
  reminderLabel,
  rescale,
} from "../composables/ruleForm.js";
import { capitalize, formatDay, formatMoney } from "../composables/recurringFormat.js";
import { currencyColor } from "../data/currency-colors.js";
import { useCurrencyStore } from "../stores/currency.js";
import { useRecurringStore } from "../stores/recurring.js";
import { useToastStore } from "../stores/toast.js";
import BaseSheet from "./BaseSheet.vue";
import ConfirmDeleteSheet from "./ConfirmDeleteSheet.vue";
import ScopeSelector from "./ScopeSelector.vue";

const KIND_OPTIONS = [
  { value: "calendar", label: "Payment on a date" },
  { value: "interval", label: "Supply to restock" },
];
const AMOUNT_OPTIONS = [
  { value: "any", label: "Any amount" },
  { value: "range", label: "Only amounts in a range" },
];
const REMIND_OFFSETS = Array.from(
  { length: LATEST_REMINDER_DAYS - EARLIEST_REMINDER_DAYS + 1 },
  (_, i) => EARLIEST_REMINDER_DAYS + i,
);

const props = defineProps({
  open: { type: Boolean, default: false },
  // { rule } to edit one, or { query, expense } where `query` selects the prefill
  // and `expense` describes an expense the server may not know yet.
  source: { type: Object, default: null },
  pendingSync: { type: Boolean, default: false },
});
const emit = defineEmits(["close"]);

const store = useRecurringStore();
const currencyStore = useCurrencyStore();
const toast = useToastStore();

const form = ref(null);
const rule = ref(null);
const expense = ref(null);
const ready = ref(false);
const loadError = ref("");
const errors = ref({});
const busy = ref(false);
const confirmingDelete = ref(false);
// Set while the user decides what to do with an expense that fits an existing reminder.
const choice = ref(null);
const separate = ref(false);
let touched = new Set();
let filled = null;
let clientRuleId = null;
let session = 0;

const amountMode = computed(() => effectiveAmountMode(form.value));
const currencies = computed(() => [...new Set([form.value.currency, ...currencyStore.codes])]);
const eyebrow = computed(() => {
  if (choice.value) return "REMINDER";
  return rule.value ? "EDIT REMINDER" : "NEW REMINDER";
});
const needsKind = computed(() => !form.value?.kind);
const needsInterval = computed(
  () => form.value.kind === "interval" && !String(form.value.intervalDays).trim(),
);

// Choices made while the proposal was loading win over it.
function fill(next) {
  filled = { ...next };
  for (const key of touched) next[key] = form.value[key];
  form.value = next;
  rescaleRange();
}

function rescaleRange() {
  for (const bound of ["low", "high"]) {
    if (!touched.has(bound)) {
      form.value[bound] = rescale(filled[bound], filled.amount, form.value.amount);
    }
  }
}

function edit(key, value) {
  touched.add(key);
  form.value[key] = value;
  errors.value = {};
  if (key === "amount") rescaleRange();
}

function showRule(existing) {
  rule.value = existing;
  fill(formFromRule(existing, currencyStore.preferredCode));
  ready.value = true;
}

function chooseExisting() {
  const { existing } = choice.value;
  choice.value = null;
  showRule(existing);
}

function chooseSeparate() {
  const { proposal } = choice.value;
  choice.value = null;
  separate.value = true;
  touched.delete("kind");
  touched.delete("amountMode");
  fill(formFromProposal(proposal));
  ready.value = true;
}

async function loadPrefill() {
  const current = session;
  loadError.value = "";
  try {
    const prefill = await fetchPrefill(props.source.query);
    if (current !== session) return;
    expense.value = prefill.expense;
    if (prefill.existing_rule && prefill.separate_proposal) {
      choice.value = { existing: prefill.existing_rule, proposal: prefill.separate_proposal };
      return;
    }
    if (prefill.existing_rule) {
      showRule(prefill.existing_rule);
      return;
    }
    fill(formFromProposal(prefill.proposal, prefill.missing));
    ready.value = true;
  } catch (err) {
    if (current === session) loadError.value = err?.message || "Couldn't load the reminder";
  }
}

function start() {
  touched = new Set();
  clientRuleId = crypto.randomUUID();
  form.value = null;
  rule.value = null;
  choice.value = null;
  separate.value = false;
  expense.value = props.source.expense ?? null;
  ready.value = false;
  loadError.value = "";
  errors.value = {};
  busy.value = false;
  if (props.source.rule) {
    showRule(props.source.rule);
  } else if (props.pendingSync) {
    fill(formFromExpense(props.source.expense));
  } else {
    void loadPrefill();
  }
}

watch(
  () => props.open,
  (isOpen) => {
    session += 1;
    confirmingDelete.value = false;
    if (isOpen) start();
  },
  { immediate: true },
);

watch(
  () => props.pendingSync,
  (pending) => {
    if (props.open && !pending && !ready.value) void loadPrefill();
  },
);

async function run(action, message) {
  if (busy.value) return false;
  const current = session;
  busy.value = true;
  try {
    const result = await action();
    toast.show(message, "success");
    window.dispatchEvent(new Event("online"));
    if (current === session && result) rule.value = result;
    return current === session;
  } catch (err) {
    if (err?.existingRule) {
      toast.show(err.message, "info");
      if (current === session) {
        touched = new Set();
        separate.value = false;
        showRule(err.existingRule);
      }
      return false;
    }
    toast.show(err?.message || "Couldn't save the reminder", "error");
    if (current === session && rule.value && err?.status === 404) emit("close");
    return false;
  } finally {
    if (current === session) busy.value = false;
  }
}

async function save() {
  if (!ready.value) return;
  const checked = bodyFromForm(form.value);
  if (separate.value && !checked.errors.amount && checked.body?.amount === undefined) {
    checked.errors.amount = "Enter the usual amount, it tells the two reminders apart";
  }
  errors.value = checked.errors;
  if (Object.keys(checked.errors).length > 0) return;
  const current = session;
  const renewId = () => {
    const id = crypto.randomUUID();
    if (current === session) clientRuleId = id;
    return id;
  };
  const action = rule.value
    ? () => store.updateRule(rule.value.id, checked.body)
    : () =>
        store.createRule(
          {
            client_rule_id: clientRuleId,
            expense_id: expense.value.id,
            ...(separate.value && { separate: true }),
          },
          checked.body,
          renewId,
        );
  if (await run(action, "Reminder saved")) emit("close");
}

function togglePause() {
  const { id, paused } = rule.value;
  return paused
    ? run(() => store.resumeRule(id), "Reminder resumed")
    : run(() => store.pauseRule(id), "Reminder paused");
}

async function confirmDelete() {
  if (await run(() => store.deleteRule(rule.value.id), "Reminder deleted")) emit("close");
}
</script>

<template>
  <BaseSheet
    :open="open"
    :dimmed="confirmingDelete"
    :z-index="50"
    :aria-label="capitalize(eyebrow.toLowerCase())"
    data-testid="rule-sheet"
    @close="emit('close')"
  >
    <template #header>
      <span class="sheet-eyebrow">{{ eyebrow }}</span>
      <p v-if="expense" class="sheet-source" data-testid="rule-source">
        {{ capitalize(expense.label || expense.category_name) }} · {{ formatDay(expense.date) }} ·
        {{ formatMoney(expense.amount, expense.currency) }}
      </p>
    </template>

    <p v-if="pendingSync" class="sheet-note" role="status" data-testid="rule-pending">
      Pending sync. You can save this reminder once the expense reaches the server.
    </p>
    <div v-if="loadError" class="sheet-note sheet-note--error" role="alert" data-testid="rule-load-error">
      <span>{{ loadError }}</span>
      <button type="button" class="btn-inline" data-testid="rule-retry" @click="loadPrefill">Retry</button>
    </div>

    <div v-if="choice" class="rule-choice" data-testid="rule-choice">
      <p>
        This expense already fits the reminder
        <span class="confirm-highlight">{{ capitalize(choice.existing.label) }}</span>, usually
        {{ formatMoney(choice.existing.amount, choice.existing.currency) }}.
      </p>
      <button type="button" class="btn-choice" data-testid="rule-choose-existing" @click="chooseExisting">
        Edit this reminder
      </button>
      <button type="button" class="btn-choice" data-testid="rule-choose-separate" @click="chooseSeparate">
        Create a separate one
      </button>
    </div>

    <div v-else-if="!form && !loadError" class="skeleton-rows" aria-label="Loading">
      <div class="skeleton-row" />
      <div class="skeleton-row" />
    </div>

    <template v-else-if="form">
      <div class="field-block">
        <div class="field-label">NAME</div>
        <input
          :value="form.label"
          type="text"
          :maxlength="LABEL_MAX"
          autocomplete="off"
          class="field-input"
          aria-label="Name"
          data-testid="rule-label"
          @input="edit('label', $event.target.value)"
        />
        <p v-if="errors.label" class="field-error">{{ errors.label }}</p>
        <p v-if="rule?.matches" class="field-hint field-hint--below" data-testid="rule-matches">
          <template v-if="rule.matches.name">
            Matches “{{ rule.matches.name }}” in {{ rule.matches.category_name }}
          </template>
          <template v-else>Matches expenses without a description in {{ rule.matches.category_name }}</template>
        </p>
      </div>

      <div v-if="!separate" class="field-block">
        <div class="field-label">
          TYPE <span v-if="needsKind" class="field-needed">choose one</span>
        </div>
        <ScopeSelector
          :model-value="form.kind"
          :options="KIND_OPTIONS"
          data-testid="rule-kind"
          @update:model-value="edit('kind', $event)"
        />
        <p v-if="errors.kind" class="field-error">{{ errors.kind }}</p>
      </div>

      <div v-if="form.kind" class="field-block">
        <div class="field-label">
          SCHEDULE <span v-if="needsInterval" class="field-needed">enter the number of days</span>
        </div>
        <div v-if="form.kind === 'calendar'" class="inline-fields">
          <span>Day</span>
          <input
            :value="form.day"
            type="text"
            inputmode="numeric"
            autocomplete="off"
            class="field-input field-input--short"
            aria-label="Day of the month"
            data-testid="rule-day"
            @input="edit('day', $event.target.value)"
          />
          <span>every</span>
          <input
            :value="form.everyMonths"
            type="text"
            inputmode="numeric"
            autocomplete="off"
            class="field-input field-input--short"
            aria-label="Months between payments"
            data-testid="rule-months"
            @input="edit('everyMonths', $event.target.value)"
          />
          <span>{{ form.everyMonths === "1" ? "month" : "months" }}</span>
        </div>
        <div v-else class="inline-fields">
          <input
            :value="form.intervalDays"
            type="text"
            inputmode="numeric"
            autocomplete="off"
            class="field-input field-input--short"
            :class="{ 'is-needed': needsInterval }"
            aria-label="Days after my last purchase"
            data-testid="rule-interval"
            @input="edit('intervalDays', $event.target.value)"
          />
          <span>days after my last purchase</span>
        </div>
        <p v-if="errors.schedule" class="field-error">{{ errors.schedule }}</p>
      </div>

      <div v-if="form.kind" class="field-block">
        <div class="field-label">MATCH</div>
        <p v-if="separate" class="field-hint" data-testid="rule-separate-note">
          Amounts are split between the reminders, so one payment never counts for the wrong one.
        </p>
        <ScopeSelector
          v-else
          :model-value="amountMode"
          :options="AMOUNT_OPTIONS"
          data-testid="rule-amount-mode"
          @update:model-value="edit('amountMode', $event)"
        />
        <div v-if="amountMode === 'range'" class="amount-grid">
          <label class="amount-field">
            <span class="field-label">Currency</span>
            <select
              :value="form.currency"
              class="currency-select"
              :style="{ backgroundColor: currencyColor(form.currency) }"
              data-testid="rule-currency"
              @change="edit('currency', $event.target.value)"
            >
              <option v-for="code in currencies" :key="code" :value="code">{{ code }}</option>
            </select>
          </label>
          <label v-if="form.kind === 'calendar'" class="amount-field">
            <span class="field-label">Usual</span>
            <input
              :value="form.amount"
              type="text"
              inputmode="decimal"
              autocomplete="off"
              class="field-input field-input--num"
              data-testid="rule-amount"
              @input="edit('amount', $event.target.value)"
            />
          </label>
          <label class="amount-field amount-field--from">
            <span class="field-label">From</span>
            <input
              :value="form.low"
              type="text"
              inputmode="decimal"
              autocomplete="off"
              placeholder="any"
              class="field-input field-input--num"
              data-testid="rule-low"
              @input="edit('low', $event.target.value)"
            />
          </label>
          <label class="amount-field">
            <span class="field-label">To</span>
            <input
              :value="form.high"
              type="text"
              inputmode="decimal"
              autocomplete="off"
              placeholder="any"
              class="field-input field-input--num"
              data-testid="rule-high"
              @input="edit('high', $event.target.value)"
            />
          </label>
        </div>
        <p v-if="errors.amount" class="field-error">{{ errors.amount }}</p>
      </div>

      <div v-if="form.kind" class="field-block">
        <div class="field-label">REMIND ME</div>
        <select
          :value="form.remind"
          class="remind-select"
          aria-label="Remind me"
          data-testid="rule-remind"
          @change="edit('remind', Number($event.target.value))"
        >
          <option v-for="offset in REMIND_OFFSETS" :key="offset" :value="offset">
            {{ reminderLabel(offset) }}
          </option>
        </select>
        <p v-if="errors.remind" class="field-error">{{ errors.remind }}</p>
      </div>

      <div
        v-if="rule"
        class="state-divider"
        :class="{ 'state-divider--active': !rule.paused }"
        data-testid="rule-state"
      >
        <component
          :is="rule.paused ? EyeOff : Eye"
          :size="12"
          :aria-label="rule.paused ? 'Paused' : 'Active'"
          role="img"
        />
        <div class="state-divider-line" />
        <button
          type="button"
          class="btn-pause"
          :disabled="busy"
          data-testid="rule-pause"
          @click="togglePause"
        >
          <Power :size="14" aria-hidden="true" />
          {{ rule.paused ? "Resume reminder" : "Pause reminder" }}
        </button>
      </div>
    </template>

    <template #footer>
      <button
        v-if="rule"
        type="button"
        class="btn-delete"
        data-testid="rule-delete"
        @click="confirmingDelete = true"
      >
        <Trash2 :size="14" aria-hidden="true" />
        Delete
      </button>
      <button type="button" class="btn-cancel" @click="emit('close')">Cancel</button>
      <button
        v-if="!choice"
        type="button"
        class="btn btn-primary save-btn"
        :disabled="!ready || pendingSync || busy || needsKind"
        data-testid="rule-save"
        @click="save"
      >
        Save
      </button>
    </template>
  </BaseSheet>

  <ConfirmDeleteSheet
    :open="open && confirmingDelete"
    title="Delete this reminder?"
    destructive-label="Delete"
    :loading="busy"
    @cancel="confirmingDelete = false"
    @confirm="confirmDelete"
  >
    <template #body>
      <span class="confirm-highlight">{{ rule?.label }}</span> will no longer remind you. Your
      expenses stay. This can't be undone.
    </template>
  </ConfirmDeleteSheet>
</template>

<style scoped>
.sheet-source {
  margin-top: 0.25rem;
  font-size: 0.8rem;
  color: var(--muted);
  overflow-wrap: anywhere;
}

.sheet-note {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  margin-bottom: 1rem;
  font-size: 0.8rem;
  color: var(--warning);
}

.sheet-note--error {
  color: var(--error);
}

.rule-choice {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
  font-size: 0.9rem;
}

.btn-choice {
  min-height: 44px;
  padding: 0.5rem 0.75rem;
  background: var(--field);
  border: 1px solid var(--border);
  border-radius: 8px;
  color: var(--recurring);
  font-size: 0.9rem;
  font-weight: 600;
  cursor: pointer;
}

.field-hint {
  font-size: 0.8rem;
  color: var(--muted);
}

.field-block {
  margin-bottom: 1.25rem;
}

.field-hint--below {
  margin-top: 0.4rem;
  overflow-wrap: anywhere;
}

.field-label {
  font-size: 0.62rem;
  font-weight: 700;
  letter-spacing: 0.07em;
  text-transform: uppercase;
  color: var(--muted);
  margin-bottom: 0.4rem;
}

.field-needed {
  margin-left: 0.35rem;
  color: var(--warning);
}

.field-input {
  background: var(--field);
  border: 1px solid var(--border);
  padding: 0.55rem 0.75rem;
  font-size: 0.9rem;
}

.field-input:focus {
  outline: 2px solid var(--accent);
  outline-offset: 1px;
  border-color: transparent;
}

.field-input--short {
  width: 3.5rem;
  text-align: center;
  font-family: var(--font-num);
}

.field-input--num {
  text-align: right;
  font-family: var(--font-num);
}

.field-input.is-needed {
  border-color: var(--warning);
}

.field-error {
  margin-top: 0.3rem;
  font-size: 0.72rem;
  color: var(--error);
}

.inline-fields {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
  font-size: 0.9rem;
}

.amount-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0.6rem 0.75rem;
  margin-top: 0.75rem;
}

.amount-field {
  display: block;
  min-width: 0;
  margin: 0;
}

.amount-field .field-label {
  display: block;
}

.amount-field--from {
  grid-column: 1;
}

.currency-select {
  width: auto;
  padding: 0.5rem 2.25rem 0.5rem 0.75rem;
  border: none;
  border-radius: 8px;
  color: #fff;
  font-family: var(--font-num);
  font-size: 0.85rem;
  font-weight: 700;
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' viewBox='0 0 12 12'%3E%3Cpath fill='%23fff' d='M6 8L1 3h10z'/%3E%3C/svg%3E");
}

.remind-select {
  font-size: 0.9rem;
}

.state-divider {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 0.5rem;
  color: var(--muted-2);
}

.state-divider--active {
  color: var(--accent);
}

.state-divider-line {
  flex: 1;
  border-top: 1px dashed var(--border-strong);
}

.state-divider--active .state-divider-line {
  height: 1px;
  border: none;
  background: linear-gradient(to right, var(--accent), transparent);
  opacity: 0.4;
}

.btn-pause {
  display: inline-flex;
  align-items: center;
  gap: 0.4rem;
  min-height: 44px;
  padding: 0.5rem 0.75rem;
  background: none;
  border: 1px solid var(--border);
  border-radius: 8px;
  color: var(--text);
  font-size: 0.85rem;
  cursor: pointer;
}

.btn-delete {
  display: inline-flex;
  align-items: center;
  gap: 0.3rem;
  padding: 0.5rem 0.7rem;
  background: transparent;
  border: 1px solid rgba(239, 68, 68, 0.30);
  border-radius: 8px;
  color: #fca5a5;
  font-size: 0.85rem;
  cursor: pointer;
  flex-shrink: 0;
}

.btn-cancel {
  flex: 1;
  padding: 0.5rem 1rem;
  background: none;
  border: 1px solid var(--border);
  border-radius: 8px;
  color: var(--muted);
  font-size: 0.9rem;
  cursor: pointer;
}

.save-btn {
  flex: 1;
  padding: 0.5rem 1rem;
  font-size: 0.9rem;
  background: var(--recurring);
  color: var(--recurring-ink);
}

.save-btn:hover {
  background: var(--recurring);
}

.confirm-highlight {
  font-weight: 600;
  color: var(--text);
}

.skeleton-rows {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}

.skeleton-row {
  height: 62px;
  background: var(--field);
  border: 1px solid var(--border);
  border-radius: 10px;
  animation: skeleton-pulse 1.4s ease-in-out infinite;
}

@keyframes skeleton-pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.4; }
}
</style>
