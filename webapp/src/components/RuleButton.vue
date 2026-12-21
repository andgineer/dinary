<script setup>
import { Pencil } from "@lucide/vue";

defineProps({
  // Says what opens and for which item, such as `Edit rule: Rent`.
  label: { type: String, required: true },
});
const emit = defineEmits(["open"]);
</script>

<template>
  <button
    type="button"
    class="rule-button"
    data-testid="rule-pencil"
    :title="label"
    :aria-label="label"
    @click="emit('open')"
  >
    <Pencil :size="15" aria-hidden="true" />
  </button>
</template>

<style scoped>
.rule-button {
  display: inline-flex;
  flex-shrink: 0;
  align-items: center;
  justify-content: center;
  width: 44px;
  min-height: 44px;
  padding: 0;
  background: none;
  border: none;
  border-left: 1px solid var(--border);
  color: var(--recurring);
  cursor: pointer;
}
</style>
