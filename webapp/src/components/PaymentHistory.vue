<script setup>
import { formatDay, formatTotals } from "../composables/recurringFormat.js";
import BreakdownRow from "./BreakdownRow.vue";

defineProps({
  // Newest first; null while the server is still working it out.
  items: { type: Array, default: null },
});
</script>

<template>
  <div class="history" data-testid="history">
    <span class="history-heading">History</span>
    <p v-if="!items?.length" class="history-note">{{ items ? "No entries" : "updating…" }}</p>
    <BreakdownRow
      v-for="(item, index) in items ?? []"
      :key="index"
      :label="formatDay(item.date)"
      :amount="formatTotals(item.totals)"
    />
  </div>
</template>

<style scoped>
.history {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.history-heading {
  font-size: 0.625rem;
  font-weight: 700;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--muted);
}

.history-note {
  font-size: 0.72rem;
  color: var(--muted);
}
</style>
