<script setup>
import { Pencil, Repeat } from "@lucide/vue";
import { capitalize, formatDay, formatLast } from "../composables/recurringFormat.js";

defineProps({
  label: { type: String, required: true },
  last: { type: Object, default: null },
  // The server has not worked out the last entry of a rule that was just changed.
  updating: { type: Boolean, default: false },
  dueDate: { type: String, default: null },
  duePrefix: { type: String, default: "Due" },
  hasRule: { type: Boolean, default: false },
});
const emit = defineEmits(["open"]);
</script>

<template>
  <button type="button" class="supply-row" data-testid="supply-row" @click="emit('open')">
    <span class="supply-main">
      <span class="supply-name">{{ capitalize(label) }}</span>
      <span class="supply-last" :class="{ 'is-num': last && !updating }">
        {{ updating ? "updating…" : formatLast(last) }}
      </span>
      <span v-if="dueDate" class="supply-due">{{ duePrefix }} {{ formatDay(dueDate) }}</span>
    </span>
    <span class="supply-action">
      <component :is="hasRule ? Pencil : Repeat" :size="15" aria-hidden="true" />
      <span class="visually-hidden">{{ hasRule ? "Edit reminder" : "Make this a rule" }}</span>
    </span>
  </button>
</template>

<style scoped>
.supply-row {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  min-height: 44px;
  padding: 0.55rem 0.85rem;
  background: var(--field);
  border: 1px solid var(--border);
  border-radius: 10px;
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

.supply-last.is-num {
  font-family: var(--font-num);
}

.supply-last {
  font-size: 0.75rem;
  color: var(--muted);
}

.supply-due {
  flex-basis: 100%;
  font-size: 0.75rem;
  color: var(--recurring);
}

.supply-action {
  display: inline-flex;
  flex-shrink: 0;
  color: var(--recurring);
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
