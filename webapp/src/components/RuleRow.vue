<script setup>
import { computed } from "vue";
import { Pencil, Check, Sparkles } from "@lucide/vue";
import { useCatalogStore } from "../stores/catalog.js";
import SwipeRow from "./SwipeRow.vue";

const props = defineProps({
  item: { type: Object, required: true },
});
const emit = defineEmits(["tap", "approve"]);

const catalog = useCatalogStore();

const isCorrection = computed(() => props.item.review_kind === "expense_correction");
const confidenceTier = computed(() =>
  [1, 2, 3].includes(props.item.confidence_level) ? props.item.confidence_level : 2,
);

const categoryId = computed(() => props.item.category_id);
const suggestedCategoryId = computed(() => props.item.suggested_category_id ?? props.item.category_id);

const suggestedCategory = computed(() => catalog.findCategoryById(suggestedCategoryId.value));

const llmDiffers = computed(
  () =>
    suggestedCategoryId.value &&
    Number(suggestedCategoryId.value) !== Number(categoryId.value),
);

const altCategories = computed(() => (props.item.alternative_categories ?? []).slice(0, 2));

const tags = computed(() => props.item.tags ?? []);

const usedCategoryIds = computed(() => {
  const ids = new Set();
  if (suggestedCategoryId.value) ids.add(Number(suggestedCategoryId.value));
  for (const alt of altCategories.value) ids.add(Number(alt.id));
  return ids;
});

const frequentPicks = computed(() =>
  catalog.frequentCategories.filter((c) => !usedCategoryIds.value.has(Number(c.id))),
);

function formatMoney(amount, currency) {
  const value = Number(amount);
  if (!Number.isFinite(value)) return "—";
  const formatted = value.toLocaleString(undefined, { maximumFractionDigits: 2 });
  return `${formatted} ${currency ?? ""}`.trim();
}

function approve(catId) {
  emit("approve", { item: props.item, categoryId: catId });
}
</script>

<template>
  <SwipeRow
    :panel-width="168"
    :commit-over="140"
    warning
    class="rule-row"
    :class="`row-wrap--c${confidenceTier}`"
    data-testid="doubtful-row"
    :data-rule-id="item.id"
    @tap="emit('tap')"
    @commit="approve(suggestedCategoryId)"
  >
    <template #panel="{ isCommit }">
      <button
        type="button"
        class="panel-btn"
        :class="{ 'panel-btn--shrink': isCommit }"
        aria-label="Edit"
        @click="emit('tap')"
      >
        <Pencil :size="13" aria-hidden="true" />
        Edit
      </button>
      <button
        type="button"
        class="panel-btn panel-btn--approve"
        :class="{ 'panel-btn--commit': isCommit }"
        aria-label="Approve"
        @click="approve(suggestedCategoryId)"
      >
        <Check :size="13" aria-hidden="true" />
        Approve
      </button>
    </template>

    <template #default="{ close }">
      <!-- Top row: name · store -->
      <div class="row-top">
        <span class="row-name">{{ item.name ?? item.store }}</span>
        <span v-if="item.name && item.store" class="row-store">{{ item.store }}</span>
      </div>

      <!-- Bottom row -->
      <div class="row-bottom">
        <div v-if="isCorrection" class="correction-totals">
          <span class="correction-amount" data-testid="correction-amount">
            {{ formatMoney(item.total, item.currency) }} correction
          </span>
          <span class="receipt-total" data-testid="receipt-total">
            {{ formatMoney(item.receipt_total, item.currency) }} receipt
          </span>
        </div>

        <!-- Tag chips -->
        <span v-for="tag in tags" :key="tag.id ?? tag" class="tag-chip">
          <template v-if="tag.icon">{{ tag.icon }} </template>{{ tag.name ?? tag }}
        </span>

        <!-- Approve chip (LLM suggestion) -->
        <button
          v-if="suggestedCategory"
          type="button"
          class="approve-chip"
          :data-testid="`approve-chip-${suggestedCategoryId}`"
          @click.stop="close(); approve(suggestedCategoryId)"
        >
          <Sparkles v-if="llmDiffers" :size="9" class="sparkle-icon" aria-hidden="true" />
          <Check :size="10" aria-hidden="true" />
          {{ suggestedCategory.name }}
        </button>

        <!-- Alternative chips (up to 2) -->
        <button
          v-for="alt in altCategories"
          :key="alt.id"
          type="button"
          class="alt-chip"
          :data-testid="`alt-chip-${alt.id}`"
          @click.stop="close(); approve(alt.id)"
        >
          {{ alt.name }}
        </button>

        <!-- Frequent-category quick picks -->
        <button
          v-for="cat in frequentPicks"
          :key="cat.id"
          type="button"
          class="alt-chip freq-chip"
          :data-testid="`freq-chip-${cat.id}`"
          @click.stop="close(); approve(cat.id)"
        >
          {{ cat.name }}
        </button>

        <!-- Edit icon -->
        <button
          type="button"
          class="edit-btn"
          aria-label="Edit"
          data-testid="edit-btn"
          @click.stop="close(); emit('tap')"
        >
          <Pencil :size="13" aria-hidden="true" />
        </button>
      </div>
    </template>
  </SwipeRow>
</template>

<style scoped>
.row-wrap--c1 {
  border-left-color: var(--error);
}

.row-wrap--c3 {
  border-left-color: rgba(245, 158, 11, 0.75);
}

.rule-row :deep(.row-slider) {
  padding: 0.625rem 0.75rem;
}

.panel-btn {
  gap: 3px;
  font-size: 0.68rem;
  min-width: 0;
}

.panel-btn--approve {
  background: rgba(34, 197, 94, 0.2);
  color: var(--success);
}

.panel-btn--approve.panel-btn--commit {
  background: var(--success);
  color: #000;
  flex: 2;
}

.panel-btn--shrink {
  flex: 0.5;
}

.row-top {
  display: flex;
  align-items: baseline;
  gap: 0.5rem;
  margin-bottom: 4px;
}

.row-name {
  font-weight: 700;
  font-size: 0.9375rem;
  color: var(--text);
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.row-store {
  font-size: 0.8rem;
  color: var(--muted);
  white-space: nowrap;
  flex-shrink: 0;
}

.row-bottom {
  display: flex;
  align-items: center;
  gap: 0.35rem;
  flex-wrap: wrap;
}

.correction-totals {
  display: flex;
  align-items: baseline;
  gap: 0.45rem;
  flex-basis: 100%;
  font-size: 0.74rem;
}

.correction-amount {
  color: var(--error);
  font-weight: 700;
}

.receipt-total {
  color: var(--muted);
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

.approve-chip {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  font-size: 0.72rem;
  font-weight: 600;
  padding: 2px 7px;
  border-radius: 999px;
  background: rgba(34, 197, 94, 0.15);
  color: var(--success);
  border: 1px solid rgba(34, 197, 94, 0.3);
  cursor: pointer;
  width: auto;
  transition: background 0.12s;
}

.approve-chip:hover {
  background: rgba(34, 197, 94, 0.25);
}

.sparkle-icon {
  color: #7aabff;
  flex-shrink: 0;
}

.alt-chip {
  display: inline-flex;
  align-items: center;
  font-size: 0.72rem;
  padding: 2px 7px;
  border-radius: 999px;
  background: var(--field);
  border: 1px solid var(--border);
  color: var(--muted);
  cursor: pointer;
  width: auto;
  transition: border-color 0.12s;
}

.alt-chip:hover {
  border-color: var(--border-strong);
}

.edit-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  background: none;
  border: none;
  color: var(--muted-2);
  cursor: pointer;
  border-radius: 6px;
  margin-left: auto;
  flex-shrink: 0;
  transition: color 0.12s;
}

.edit-btn:hover {
  color: var(--text);
}
</style>
