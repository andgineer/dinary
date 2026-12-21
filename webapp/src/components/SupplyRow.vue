<script setup>
import { ChevronDown } from "@lucide/vue";
import { capitalize, formatLast } from "../composables/recurringFormat.js";
import BreakdownPanel from "./BreakdownPanel.vue";
import RuleButton from "./RuleButton.vue";
import SuggestionDetails from "./SuggestionDetails.vue";

defineProps({
  item: { type: Object, required: true },
  expanded: { type: Boolean, default: false },
  // Hiding needs the server.
  canHide: { type: Boolean, default: true },
});
const emit = defineEmits(["toggle", "open-rule", "hide"]);
</script>

<template>
  <div class="supply-row" :class="{ 'is-expanded': expanded }" data-testid="supply-row">
    <div class="supply-top">
      <button
        type="button"
        class="supply-toggle"
        data-testid="supply-toggle"
        :aria-expanded="expanded ? 'true' : 'false'"
        :aria-controls="`supply-detail-${item.suggestion_id}`"
        @click="emit('toggle')"
      >
        <span class="supply-main">
          <span class="supply-name">{{ capitalize(item.label) }}</span>
          <span class="supply-last" :class="{ 'is-num': item.last }">{{ formatLast(item.last) }}</span>
        </span>
        <ChevronDown class="supply-chevron" :size="16" aria-hidden="true" />
      </button>
      <RuleButton :label="`Create rule: ${capitalize(item.label)}`" @open="emit('open-rule')" />
    </div>
    <BreakdownPanel v-if="expanded" :id="`supply-detail-${item.suggestion_id}`" state="ready">
      <SuggestionDetails
        :label="item.label"
        :history="item.history"
        :can-hide="canHide"
        @create="emit('open-rule')"
        @hide="emit('hide')"
      />
    </BreakdownPanel>
  </div>
</template>

<style scoped>
.supply-row {
  background: var(--field);
  border: 1px solid var(--border);
  border-radius: 10px;
}

.supply-top {
  display: flex;
  align-items: stretch;
}

.supply-toggle {
  display: flex;
  flex: 1;
  align-items: center;
  gap: 12px;
  min-width: 0;
  min-height: 44px;
  padding: 0.55rem 0.85rem;
  background: none;
  border: none;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
}

.supply-main {
  display: flex;
  flex: 1;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: 2px 12px;
  min-width: 0;
}

.supply-name {
  min-width: 0;
  font-size: 0.9375rem;
  font-weight: 600;
  overflow-wrap: anywhere;
}

.supply-last {
  font-size: 0.75rem;
  color: var(--muted);
}

.supply-last.is-num {
  font-family: var(--font-num);
}

.supply-chevron {
  flex-shrink: 0;
  color: var(--muted-2);
  transition: transform 0.15s ease;
}

.is-expanded .supply-chevron {
  transform: rotate(180deg);
}
</style>
