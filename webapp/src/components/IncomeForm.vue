<script setup>
import { ref, onMounted } from "vue";
import CurrencyAmountRow from "./CurrencyAmountRow.vue";
import IncomeFields from "./IncomeFields.vue";
import { useCurrencyStore } from "../stores/currency.js";
import { useIncomeStore } from "../stores/income.js";
import { useToastStore } from "../stores/toast.js";
import { incomeDatesError } from "../composables/dateInput.js";
import { followingDefault, onReturnToApp } from "../composables/followingDefault.js";
import { localIsoDay } from "../composables/recurringFormat.js";

const currency = useCurrencyStore();
const incomeStore = useIncomeStore();
const toast = useToastStore();

const props = defineProps({
  disabled: { type: Boolean, default: false },
});
const emit = defineEmits(["saved"]);

function defaultIncomeMonth() {
  const now = new Date();
  // Salary for the previous month is paid on the 5th (or earlier if weekend),
  // so on days 1–5 the income being entered is for the previous month.
  const d = now.getDate() <= 5 ? new Date(now.getFullYear(), now.getMonth() - 1, 1) : now;
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

const amount = ref("");
const selectedCurrency = ref("");
const month = followingDefault(defaultIncomeMonth);
const day = followingDefault(() => localIsoDay());
const monthValue = month.value;
const dateValue = day.value;
const comment = ref("");
const submitting = ref(false);

onMounted(async () => {
  try {
    await currency.loadIfNeeded();
  } catch {}
  if (!selectedCurrency.value) {
    selectedCurrency.value = currency.defaultCode || "RSD";
  }
});

function followToday() {
  month.follow();
  day.follow();
}

onReturnToApp(followToday);

async function save() {
  if (props.disabled || submitting.value) return;
  if (!navigator.onLine) {
    toast.show("Not available offline", "info");
    return;
  }
  const rawAmount = String(amount.value).replace(",", ".").trim();
  const parsed = Number.parseFloat(rawAmount);
  if (!rawAmount || Number.isNaN(parsed) || parsed <= 0) {
    toast.show("Enter a valid amount", "error");
    return;
  }
  followToday();
  const datesError = incomeDatesError(monthValue.value, dateValue.value);
  if (datesError) {
    toast.show(datesError, "error");
    return;
  }
  const code = selectedCurrency.value || currency.defaultCode || "EUR";

  const [yearStr, monthStr] = monthValue.value.split("-");
  submitting.value = true;
  try {
    await incomeStore.add({
      year: parseInt(yearStr, 10),
      month: parseInt(monthStr, 10),
      income_date: dateValue.value,
      amount_original: parsed,
      currency_original: code,
      comment: comment.value || null,
    });
    currency.setLastUsed(code);
    amount.value = "";
    comment.value = "";
    month.restart();
    day.restart();
    window.dispatchEvent(new Event("online"));
    emit("saved");
  } catch {
    // errors handled by store
  } finally {
    submitting.value = false;
  }
}

defineExpose({ save });
</script>

<template>
  <div class="card" :style="disabled ? { opacity: 0.55, pointerEvents: 'none' } : {}">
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
  </div>
</template>

<style scoped>
.income-fields {
  margin-top: 0.6rem;
}
</style>
