<script setup>
import { capitalize } from "../composables/recurringFormat.js";
import PaymentHistory from "./PaymentHistory.vue";

defineProps({
  label: { type: String, required: true },
  history: { type: Array, default: null },
  // Hiding needs the server.
  canHide: { type: Boolean, default: true },
});
const emit = defineEmits(["create", "hide"]);
</script>

<template>
  <div class="suggestion-details">
    <PaymentHistory :items="history" />
    <div class="suggestion-actions">
      <button
        type="button"
        class="suggestion-action"
        data-testid="suggestion-create"
        :aria-label="`Create rule: ${capitalize(label)}`"
        @click="emit('create')"
      >
        Create rule
      </button>
      <button
        type="button"
        class="suggestion-action suggestion-action--muted"
        data-testid="suggestion-hide"
        :disabled="!canHide"
        :aria-label="`Never show: ${capitalize(label)}`"
        @click="emit('hide')"
      >
        Never show
      </button>
    </div>
  </div>
</template>

<style scoped>
.suggestion-details {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.suggestion-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0 20px;
}

.suggestion-action {
  min-height: 44px;
  padding: 0;
  background: none;
  border: none;
  color: var(--recurring);
  font-size: 0.8rem;
  font-weight: 600;
  cursor: pointer;
}

.suggestion-action--muted {
  color: var(--muted);
}

.suggestion-action:disabled {
  opacity: 0.5;
  cursor: default;
}
</style>
