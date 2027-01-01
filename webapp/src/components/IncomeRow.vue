<script setup>
import { Pencil } from "@lucide/vue";
import SwipeRow from "./SwipeRow.vue";
import { useToastStore } from "../stores/toast.js";
import { useOnline } from "../composables/useOnline.js";

const props = defineProps({
  income: { type: Object, required: true },
});
const emit = defineEmits(["tap"]);

const toast = useToastStore();
const { isOnline } = useOnline();

function monthLabel(year, month) {
  if (!year || !month) return "";
  return new Date(year, month - 1, 1).toLocaleString("en", { month: "long", year: "numeric" });
}

function dateLabel(income_date) {
  if (!income_date) return "";
  const [y, m, d] = income_date.split("-");
  return new Date(Number(y), Number(m) - 1, Number(d)).toLocaleString("en", {
    day: "numeric",
    month: "short",
  });
}

function onEditTap() {
  if (!isOnline.value) {
    toast.show("Not available offline", "info");
    return;
  }
  emit("tap");
}
</script>

<template>
  <SwipeRow class="income-row" data-testid="income-row" @tap="onEditTap" @commit="onEditTap">
    <template #panel="{ isCommit }">
      <button
        type="button"
        class="panel-btn"
        :class="{ 'panel-btn--commit': isCommit, 'panel-btn--offline': !isOnline }"
        aria-label="Edit income"
        @click="onEditTap"
      >
        <Pencil :size="14" aria-hidden="true" />
        Edit
      </button>
    </template>

    <div class="row-top">
      <span class="row-date">{{ monthLabel(income.year, income.month) }}</span>
      <span class="row-amount">
        <span class="row-amount-num">+{{ income.amount.toFixed(2) }}</span>
        <span class="row-amount-cur"> {{ income.currency }}</span>
      </span>
    </div>
    <div class="row-bottom">
      <span v-if="income.comment" class="row-secondary">{{ dateLabel(income.income_date) }} · {{ income.comment }}</span>
      <span v-else class="row-secondary">{{ dateLabel(income.income_date) }} · {{ income.currency_original }} {{ income.amount_original?.toFixed(2) }}</span>
    </div>
  </SwipeRow>
</template>

<style scoped>
.income-row {
  border-left: 4px solid var(--success);
  border-radius: 0 10px 10px 0;
}

.panel-btn {
  background: var(--success);
  color: #04140a;
  font-weight: 600;
}

.panel-btn--offline {
  background: var(--surface-2);
  color: var(--muted);
}

.panel-btn--commit {
  filter: brightness(1.1);
}

.row-top {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  margin-bottom: 3px;
}

.row-date {
  font-size: 0.9375rem;
  font-weight: 600;
  color: var(--text);
}

.row-amount {
  font-family: var(--font-num);
  font-size: 0.9rem;
}

.row-amount-num {
  color: var(--success);
  font-weight: 600;
}

.row-amount-cur {
  color: var(--muted);
  font-size: 0.78rem;
}

.row-bottom {
  display: flex;
  align-items: center;
}

.row-secondary {
  font-size: 0.72rem;
  color: var(--muted);
  font-family: var(--font-num);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 100%;
}
</style>
