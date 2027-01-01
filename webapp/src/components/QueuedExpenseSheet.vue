<script setup>
import { ref } from "vue";
import BaseSheet from "./BaseSheet.vue";
import ExpenseForm from "./ExpenseForm.vue";

defineProps({
  entry: { type: Object, required: true },
});
const emit = defineEmits(["close"]);

const form = ref(null);

function cancel() {
  if (!form.value?.submitting) emit("close");
}
</script>

<template>
  <BaseSheet open tall aria-label="Edit queued expense" data-testid="queued-expense-sheet" @close="cancel">
    <template #header>
      <div class="sheet-eyebrow">EDIT QUEUED EXPENSE</div>
    </template>

    <p class="rejection" role="alert" data-testid="rejection-reason">Rejected: {{ entry.send_error }}</p>
    <div class="queued-form">
      <ExpenseForm ref="form" :queued="entry" @corrected="emit('close')" />
    </div>

    <template #footer>
      <button type="button" class="btn-cancel" :disabled="form?.submitting" data-testid="queued-cancel" @click="cancel">
        Cancel
      </button>
      <button
        type="button"
        class="btn btn-primary save-btn"
        :disabled="form?.submitting"
        data-testid="queued-save"
        @click="form.save()"
      >
        Save
      </button>
    </template>
  </BaseSheet>
</template>

<style scoped>
.rejection {
  margin: 0 0 0.75rem;
  color: var(--error);
  font-size: 0.85rem;
}

.queued-form :deep(.card) {
  padding: 0;
}

.btn-cancel {
  flex: 1;
  padding: 0.5rem 1rem;
  background: none;
  border: 1px solid var(--border);
  border-radius: 8px;
  color: var(--muted);
  font-size: 0.9rem;
  cursor: pointer;
}

.save-btn {
  flex: 1;
  padding: 0.5rem 1rem;
  font-size: 0.9rem;
  background: var(--expense);
}
</style>
