<script setup>
import { ref, watch } from "vue";
import { Trash2 } from "@lucide/vue";
import BaseSheet from "./BaseSheet.vue";
import ConfirmDeleteSheet from "./ConfirmDeleteSheet.vue";
import CurrencyAmountRow from "./CurrencyAmountRow.vue";
import IncomeFields from "./IncomeFields.vue";
import { useIncomeStore } from "../stores/income.js";
import { useToastStore } from "../stores/toast.js";
import { useCurrencyStore } from "../stores/currency.js";
import { incomeDatesError } from "../composables/dateInput.js";

const props = defineProps({
  open: { type: Boolean, default: false },
  income: { type: Object, default: null },
  // Values entered for an income that turned out to be saved already, to start from.
  changes: { type: Object, default: null },
});
const emit = defineEmits(["close"]);

const incomeStore = useIncomeStore();
const toast = useToastStore();
const currencyStore = useCurrencyStore();

const amount = ref("");
const selectedCurrency = ref("");
const monthValue = ref("");
const dateValue = ref("");
const comment = ref("");
const submitting = ref(false);
const confirmingDelete = ref(false);
const deleting = ref(false);

function showChanges(changes) {
  amount.value = changes.amount;
  selectedCurrency.value = changes.currency;
  monthValue.value = changes.month;
  dateValue.value = changes.date;
  comment.value = changes.comment;
}

watch(
  () => props.open,
  (isOpen) => {
    if (!isOpen) {
      confirmingDelete.value = false;
      return;
    }
    amount.value = props.income?.amount_original != null ? String(props.income.amount_original) : "";
    selectedCurrency.value = props.income?.currency_original || currencyStore.defaultCode || "EUR";
    const y = props.income?.year;
    const m = props.income?.month;
    monthValue.value = y && m ? `${y}-${String(m).padStart(2, "0")}` : "";
    dateValue.value = props.income?.income_date ?? "";
    comment.value = props.income?.comment ?? "";
    if (props.changes) showChanges(props.changes);
    submitting.value = false;
  },
  { immediate: true },
);

function monthLabel(income) {
  if (!income?.year || !income?.month) return "";
  return new Date(income.year, income.month - 1, 1).toLocaleString("en", {
    month: "long",
    year: "numeric",
  });
}

async function save() {
  if (submitting.value || !props.income) return;
  const parsed = Number.parseFloat(String(amount.value).replace(",", "."));
  if (!amount.value || Number.isNaN(parsed) || parsed <= 0) {
    toast.show("Enter a valid amount", "error");
    return;
  }
  const datesError = incomeDatesError(monthValue.value, dateValue.value);
  if (datesError) {
    toast.show(datesError, "error");
    return;
  }
  const [yearStr, monthStr] = monthValue.value.split("-");
  submitting.value = true;
  try {
    await incomeStore.patch(props.income.id, {
      year: parseInt(yearStr, 10),
      month: parseInt(monthStr, 10),
      amount_original: parsed,
      currency_original: selectedCurrency.value,
      income_date: dateValue.value,
      comment: comment.value,
    });
    emit("close");
  } catch {
    // error toast handled by store
  } finally {
    submitting.value = false;
  }
}

async function confirmDelete() {
  if (deleting.value || !props.income) return;
  deleting.value = true;
  try {
    await incomeStore.remove(props.income.id);
    confirmingDelete.value = false;
    emit("close");
  } catch {
    // error toast handled by store
  } finally {
    deleting.value = false;
  }
}
</script>

<template>
  <BaseSheet
    :open="open"
    :dimmed="confirmingDelete"
    aria-label="Edit income"
    data-testid="income-edit-sheet"
    @close="emit('close')"
  >
    <template #header>
      <span class="sheet-eyebrow">EDIT INCOME</span>
    </template>

    <p v-if="changes && income" class="already-saved" role="alert" data-testid="already-saved">
      This income was already saved as {{ income.amount_original }} {{ income.currency_original }} for
      {{ monthLabel(income) }}. Save to apply your changes to it, or close to keep it as it is.
    </p>
    <CurrencyAmountRow
      v-model:amount="amount"
      v-model:currency="selectedCurrency"
      fallback-currency="EUR"
      focus-color="var(--success)"
    />
    <IncomeFields
      v-model:month="monthValue"
      v-model:date="dateValue"
      v-model:comment="comment"
      class="income-fields"
    />

    <template #footer>
      <button
        type="button"
        class="btn-delete"
        data-testid="delete-btn"
        @click="confirmingDelete = true"
      >
        <Trash2 :size="14" aria-hidden="true" />
        Delete
      </button>
      <button
        type="button"
        class="btn-save"
        :disabled="submitting"
        data-testid="save-btn"
        @click="save"
      >
        Save
      </button>
    </template>
  </BaseSheet>

  <ConfirmDeleteSheet
    :open="confirmingDelete"
    kind="income"
    title="Delete this income?"
    destructive-label="Delete"
    :loading="deleting"
    @cancel="confirmingDelete = false"
    @confirm="confirmDelete"
  >
    <template #body>
      <span v-if="income">
        Income for
        <span class="confirm-highlight">{{ monthLabel(income) }}</span>.
        This can't be undone.
      </span>
    </template>
  </ConfirmDeleteSheet>
</template>

<style scoped>
.sheet-eyebrow {
  font-size: 0.65rem;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--muted);
  text-transform: uppercase;
}

.already-saved {
  margin: 0 0 0.75rem;
  color: var(--warning);
  font-size: 0.85rem;
}

.income-fields {
  margin: 0.75rem 0 1rem;
}

.btn-delete {
  display: inline-flex;
  align-items: center;
  gap: 0.3rem;
  padding: 0.5rem 0.7rem;
  background: transparent;
  border: 1px solid rgba(239, 68, 68, 0.3);
  border-radius: 8px;
  color: #fca5a5;
  font-size: 0.85rem;
  cursor: pointer;
  white-space: nowrap;
  width: auto;
  flex-shrink: 0;
}

.btn-save {
  flex: 1;
  padding: 0.5rem 1rem;
  background: var(--success);
  color: #04140a;
  border: none;
  border-radius: 8px;
  font-size: 0.9rem;
  font-weight: 600;
  cursor: pointer;
}

.btn-save:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.confirm-highlight {
  font-family: var(--font-num);
  color: var(--text);
}
</style>
