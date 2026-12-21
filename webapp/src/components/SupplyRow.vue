<script setup>
import { EyeOff, Repeat } from "@lucide/vue";
import { capitalize, formatLast } from "../composables/recurringFormat.js";

defineProps({
  label: { type: String, required: true },
  last: { type: Object, default: null },
  // Hiding needs the server.
  canHide: { type: Boolean, default: true },
});
const emit = defineEmits(["open", "hide"]);
</script>

<template>
  <div class="supply-row" data-testid="supply-row">
    <button type="button" class="supply-open" data-testid="supply-open" @click="emit('open')">
      <span class="supply-main">
        <span class="supply-name">{{ capitalize(label) }}</span>
        <span class="supply-last" :class="{ 'is-num': last }">{{ formatLast(last) }}</span>
      </span>
      <Repeat class="supply-icon" :size="15" aria-hidden="true" />
      <span class="visually-hidden">Make this a rule</span>
    </button>
    <button
      type="button"
      class="supply-hide"
      data-testid="supply-hide"
      title="Never show"
      :aria-label="`Never show: ${capitalize(label)}`"
      :disabled="!canHide"
      @click="emit('hide')"
    >
      <EyeOff :size="15" aria-hidden="true" />
    </button>
  </div>
</template>

<style scoped>
.supply-row {
  display: flex;
  align-items: stretch;
  background: var(--field);
  border: 1px solid var(--border);
  border-radius: 10px;
}

.supply-open {
  display: flex;
  flex: 1;
  align-items: center;
  gap: 12px;
  min-width: 0;
  min-height: 44px;
  padding: 0.55rem 0 0.55rem 0.85rem;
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

.supply-icon {
  flex-shrink: 0;
  color: var(--recurring);
}

.supply-hide {
  display: inline-flex;
  flex-shrink: 0;
  align-items: center;
  justify-content: center;
  width: 44px;
  padding: 0;
  background: none;
  border: none;
  color: var(--muted);
  cursor: pointer;
}

.supply-hide:disabled {
  opacity: 0.4;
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
