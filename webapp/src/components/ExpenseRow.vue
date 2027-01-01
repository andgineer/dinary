<script setup>
import { computed } from "vue";
import { Pencil } from "@lucide/vue";
import SwipeRow from "./SwipeRow.vue";
import { formatRecordedDay } from "../composables/recurringFormat.js";

const props = defineProps({
  expense: { type: Object, required: true },
  hideStore: { type: Boolean, default: false },
  hideDate: { type: Boolean, default: false },
});
const emit = defineEmits(["tap"]);

const primaryText = computed(() => {
  const e = props.expense;
  return e.item_name ?? e.store_name ?? e.store ?? e.merchant ?? null;
});

const secondaryText = computed(() => {
  if (props.hideStore) return null;
  const e = props.expense;
  if (e.item_name && (e.store_name ?? e.store)) return e.store_name ?? e.store;
  return null;
});

const rowDate = computed(() => {
  const day = props.expense.date ?? props.expense.datetime;
  return day ? formatRecordedDay(day) : "";
});

const commentText = computed(() => props.expense.comment?.trim() || null);

const amountText = computed(() => {
  const { amount_original: amt, currency_original: cur } = props.expense;
  if (amt == null) return null;
  const n = Number(amt);
  if (!isFinite(n)) return null;
  const fmt = n.toLocaleString(undefined, { maximumFractionDigits: 2 });
  return cur ? `${fmt} ${cur}` : fmt;
});
</script>

<template>
  <SwipeRow
    :warning="expense.confidence_level != null && expense.confidence_level < 4"
    data-testid="expense-row"
    :data-expense-id="expense.id"
    @tap="emit('tap')"
    @commit="emit('tap')"
  >
    <template #panel="{ isCommit }">
      <button
        type="button"
        class="panel-btn"
        :class="{ 'panel-btn--commit': isCommit }"
        aria-label="Edit expense"
        @click="emit('tap')"
      >
        <Pencil :size="14" aria-hidden="true" />
        Edit
      </button>
    </template>

    <div v-if="primaryText" class="row-top">
      <span class="row-primary">{{ primaryText }}</span>
      <span v-if="secondaryText" class="row-store">{{ secondaryText }}</span>
    </div>
    <div class="row-bottom">
      <span v-if="!hideDate" class="row-date">{{ rowDate }}</span>
      <span class="row-category">{{ expense.category_name }}</span>
      <template v-if="expense.tags?.length">
        <span
          v-for="tag in expense.tags"
          :key="tag.id ?? tag"
          class="tag-chip"
        >
          <template v-if="tag.icon">{{ tag.icon }} </template>{{ tag.name ?? tag }}
        </span>
      </template>
      <span v-if="expense.event_name" class="event-name">· {{ expense.event_name }}</span>
      <span v-if="commentText || amountText" class="row-tail">
        <span v-if="commentText" class="row-comment" data-testid="expense-comment">{{ commentText }}</span>
        <span v-if="amountText" class="row-amount">{{ amountText }}</span>
      </span>
    </div>
  </SwipeRow>
</template>

<style scoped>
.panel-btn--commit {
  background: var(--accent);
}

.row-top {
  display: flex;
  align-items: baseline;
  gap: 0.4rem;
  margin-bottom: 3px;
}

.row-primary {
  font-weight: 600;
  font-size: 0.9375rem;
  color: var(--text);
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.row-store {
  font-size: 0.78rem;
  color: var(--muted);
  white-space: nowrap;
  flex-shrink: 0;
}

.row-bottom {
  display: flex;
  align-items: center;
  gap: 0.4rem;
  flex-wrap: wrap;
}

.row-date {
  font-size: 0.72rem;
  color: var(--muted);
  white-space: nowrap;
  flex-shrink: 0;
}

.row-category {
  font-size: 0.82rem;
  font-weight: 600;
  color: var(--text);
  white-space: nowrap;
  flex-shrink: 0;
}

.tag-chip {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  font-size: 0.68rem;
  padding: 1px 5px;
  border-radius: 999px;
  background: var(--field);
  border: 1px solid var(--border);
  color: var(--muted);
}

.event-name {
  font-size: 0.72rem;
  color: var(--muted-2);
}

.row-amount {
  margin-left: auto;
  font-size: 0.72rem;
  color: var(--muted);
  white-space: nowrap;
  flex-shrink: 0;
}

/* The comment and the amount wrap together, so a comment never leaves the amount alone on a line. */
.row-tail {
  display: flex;
  flex: 1 0 auto;
  align-items: center;
  gap: 0.4rem;
  max-width: 100%;
}

/* Zero width plus growth: the comment takes only the room left beside the amount. */
.row-comment {
  flex: 1 1 auto;
  width: 0;
  min-width: 4rem;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 0.78rem;
  color: var(--muted);
}
</style>
