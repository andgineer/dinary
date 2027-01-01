<script setup>
const month = defineModel("month", { type: String, default: "" });
const date = defineModel("date", { type: String, default: "" });
const comment = defineModel("comment", { type: String, default: "" });
</script>

<template>
  <div>
    <div class="date-row">
      <div class="date-col">
        <span class="field-label">For month</span>
        <input v-model="month" type="month" class="date-input" aria-label="Accounting month" />
      </div>
      <div class="date-col">
        <span class="field-label">Received date</span>
        <input v-model="date" type="date" class="date-input" aria-label="Received date" />
      </div>
    </div>

    <input
      v-model="comment"
      type="text"
      placeholder="Comment (optional)"
      autocomplete="off"
      class="comment-input"
      aria-label="Comment"
    />
  </div>
</template>

<style scoped>
.date-row {
  display: flex;
  gap: 12px;
}

.date-col {
  display: flex;
  flex-direction: column;
  gap: 2px;
  flex: 1;
  min-width: 0;
}

.field-label {
  font-size: 0.68rem;
  font-weight: 600;
  letter-spacing: 0.05em;
  text-transform: uppercase;
  color: var(--muted);
}

.date-input {
  width: 100%;
  background: transparent;
  border: none;
  border-bottom: 1px solid var(--border);
  border-radius: 0;
  color: var(--text);
  font-size: 0.82rem;
  padding: 0.2rem 0;
  min-width: 0;
  box-sizing: border-box;
}

.date-input:focus {
  outline: none;
  border-bottom-color: var(--success);
}

.comment-input {
  margin-top: 0.6rem;
  width: 100%;
  background: transparent;
  border: none;
  border-bottom: 1px solid var(--border);
  border-radius: 0;
  color: var(--text);
  font-size: 0.85rem;
  padding: 0.25rem 0;
  box-sizing: border-box;
}

.comment-input::placeholder {
  color: var(--muted);
}

.comment-input:focus {
  outline: none;
  border-bottom-color: var(--success);
}
</style>
