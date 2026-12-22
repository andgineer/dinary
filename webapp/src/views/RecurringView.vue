<script setup>
import { computed, ref } from "vue";
import { ChevronDown, Repeat } from "@lucide/vue";
import IconBtn from "../components/IconBtn.vue";
import PaymentRow from "../components/PaymentRow.vue";
import ReminderRow from "../components/ReminderRow.vue";
import RuleSheet from "../components/RuleSheet.vue";
import SupplyRow from "../components/SupplyRow.vue";
import { capitalize, formatAge, formatDay, localIsoDay } from "../composables/recurringFormat.js";
import { arrangeRules } from "../composables/ruleList.js";
import { useNow } from "../composables/useNow.js";
import { useRecurringRefresh } from "../composables/useRecurringRefresh.js";
import { useQueueStore } from "../stores/queue.js";
import { useReceiptQueueStore } from "../stores/receiptQueue.js";
import { useRecurringStore } from "../stores/recurring.js";
import { useToastStore } from "../stores/toast.js";

const store = useRecurringStore();
const queue = useQueueStore();
const receiptQueue = useReceiptQueueStore();
const { isOnline, failed, refresh } = useRecurringRefresh();
const now = useNow();

// One row at a time across all sections.
const expandedRow = ref(null);
const rulesOpen = ref(false);
const discoverOpen = ref(false);
const hiddenOpen = ref(false);
const sheetOpen = ref(false);
const sheetSource = ref(null);
const saving = ref(false);

const screen = computed(() => store.screen);
const paymentSections = computed(() => [
  { id: "payments", title: "Suggested payments", rows: screen.value.payments },
  { id: "worth-checking", title: "Worth checking", rows: screen.value.worth_checking },
]);
const supplySections = computed(() => [
  { id: "next-shopping", title: "Next shopping", rows: screen.value.next_shopping },
  { id: "also-consider", title: "Also consider", rows: screen.value.also_consider },
]);
const arranged = computed(() => arrangeRules(store.rules, new Date(now.value)));
const shownRules = computed(() => (rulesOpen.value ? arranged.value.all : arranged.value.nearest));
const hasLists = computed(
  () =>
    store.rules.length > 0 ||
    [...paymentSections.value, ...supplySections.value].some(({ rows }) => rows.length > 0) ||
    screen.value.discover_more.length > 0,
);

const ageLabel = computed(() =>
  screen.value?.refreshed_at
    ? `updated ${formatAge(Date.parse(screen.value.refreshed_at), now.value)}`
    : null,
);
// `stale` on today's lists means the server's last refresh failed.
const outdatedNote = computed(() => {
  const asOf = screen.value?.as_of;
  if (asOf == null) return null;
  if (asOf !== localIsoDay(new Date(now.value))) return `These results are from ${formatDay(asOf)}.`;
  return screen.value.stale ? "Couldn't update these results." : null;
});

const plural = (count, noun) => `${count} ${noun}${count === 1 ? "" : "s"}`;

const uncounted = computed(() => {
  const server = screen.value?.receipts_queue ?? {};
  const processing = (server.pending ?? 0) + (server.in_progress ?? 0) + (server.sleeping ?? 0);
  const parts = [];
  if (queue.items.length) parts.push(`${plural(queue.items.length, "expense")} waiting to sync`);
  if (receiptQueue.items.length) {
    parts.push(`${plural(receiptQueue.items.length, "receipt")} waiting to sync`);
  }
  if (processing) parts.push(`${plural(processing, "receipt")} still processing`);
  if (server.poisoned) parts.push(`${plural(server.poisoned, "receipt")} failed, see Review`);
  return parts.length ? `Not counted yet: ${parts.join(", ")}.` : null;
});

const emptyState = computed(() => {
  if (screen.value === null) {
    if (!isOnline.value) return { title: "Offline", text: "Nothing is saved on this device yet" };
    if (failed.value) return { title: "Couldn't load", text: "Tap refresh to try again" };
    return null;
  }
  if (screen.value.as_of === null) {
    return screen.value.refresh_pending
      ? { title: "Looking through your expenses", text: "The first results take a moment" }
      : { title: "No results yet", text: "Tap refresh to try again" };
  }
  if (hasLists.value) return null;
  return {
    title: "Nothing recurring yet",
    text: "It takes a few months of entries. You can make any expense recurring yourself.",
  };
});

function toggleRow(key) {
  expandedRow.value = expandedRow.value === key ? null : key;
}

const canSave = computed(() => isOnline.value && !saving.value);
const openSuggestion = (item) => openSheet({ query: { suggestion_id: item.suggestion_id } });

function openSheet(source) {
  sheetSource.value = source;
  sheetOpen.value = true;
}

async function save(change) {
  saving.value = true;
  try {
    return await change();
  } catch (err) {
    useToastStore().show(err?.message || "Couldn't save. Try again.", "error");
    return null;
  } finally {
    saving.value = false;
  }
}

async function hide(item) {
  const hidden = await save(() => store.hideProduct(item.suggestion_id));
  if (hidden) {
    useToastStore().show(`${capitalize(hidden.label)} won't be suggested. Undo it under Hidden.`, "info");
  }
}
</script>

<template>
  <div class="recurring">
    <header class="recurring-header">
      <span class="section-label">Recurring</span>
      <span v-if="screen?.as_of" class="recurring-day">{{ formatDay(screen.as_of) }}</span>
      <span class="recurring-age" data-testid="recurring-age">
        {{ store.refreshPending && isOnline ? "updating…" : ageLabel }}
      </span>
      <IconBtn icon="refresh" label="Refresh" :disabled="store.loading" @click="refresh" />
    </header>

    <div v-if="uncounted || outdatedNote || (failed && screen)" class="recurring-notes" role="status">
      <p v-if="uncounted" data-testid="note-uncounted">{{ uncounted }}</p>
      <p v-if="outdatedNote" data-testid="note-outdated">{{ outdatedNote }}</p>
      <p v-if="failed && screen" data-testid="note-failed">Couldn't get newer results.</p>
    </div>

    <div v-if="emptyState" class="empty-state" data-testid="recurring-empty">
      <div class="empty-icon"><Repeat :size="24" aria-hidden="true" /></div>
      <p class="empty-title">{{ emptyState.title }}</p>
      <p class="empty-subtitle">{{ emptyState.text }}</p>
    </div>
    <div v-else-if="!screen" class="skeleton-rows" aria-label="Loading">
      <div class="skeleton-row" />
      <div class="skeleton-row" />
    </div>

    <template v-if="screen">
      <section v-if="arranged.all.length" class="recurring-section" data-testid="my-rules">
        <h2 class="section-title">My rules</h2>
        <div id="my-rules-rows" class="section-rows">
          <ReminderRow
            v-for="rule in shownRules"
            :key="rule.id"
            :rule="rule"
            :expanded="expandedRow === `rule-${rule.id}`"
            :can-settle="canSave"
            @toggle="toggleRow(`rule-${rule.id}`)"
            @open-rule="openSheet({ rule })"
            @settle="save(() => store.settleCycle(rule.id, rule.cycle_date))"
            @unsettle="save(() => store.unsettleCycle(rule.id, rule.cycle_date))"
          />
        </div>
        <button
          v-if="arranged.nearest.length < arranged.all.length"
          type="button"
          class="section-toggle"
          :class="{ 'is-open': rulesOpen }"
          :aria-expanded="rulesOpen ? 'true' : 'false'"
          aria-controls="my-rules-rows"
          data-testid="rules-toggle"
          @click="rulesOpen = !rulesOpen"
        >
          All rules ({{ arranged.all.length }})
          <ChevronDown :size="16" aria-hidden="true" />
        </button>
      </section>

      <template v-for="section in paymentSections" :key="section.id">
        <section v-if="section.rows.length" class="recurring-section" :data-testid="section.id">
          <h2 class="section-title">{{ section.title }}</h2>
          <PaymentRow
            v-for="row in section.rows"
            :key="row.id"
            :row="row"
            :as-of="screen.as_of"
            :expanded="expandedRow === `payment-${row.id}`"
            :can-hide="canSave"
            @toggle="toggleRow(`payment-${row.id}`)"
            @open-rule="openSuggestion"
            @hide="hide"
          />
        </section>
      </template>

      <template v-for="section in supplySections" :key="section.id">
        <section v-if="section.rows.length" class="recurring-section" :data-testid="section.id">
          <h2 class="section-title">{{ section.title }}</h2>
          <SupplyRow
            v-for="item in section.rows"
            :key="item.suggestion_id"
            :item="item"
            :expanded="expandedRow === item.suggestion_id"
            :can-hide="canSave"
            @toggle="toggleRow(item.suggestion_id)"
            @open-rule="openSuggestion(item)"
            @hide="hide(item)"
          />
        </section>
      </template>

      <section v-if="screen.discover_more.length" class="recurring-section">
        <button
          type="button"
          class="section-toggle"
          :class="{ 'is-open': discoverOpen }"
          :aria-expanded="discoverOpen ? 'true' : 'false'"
          aria-controls="discover-more"
          data-testid="discover-toggle"
          @click="discoverOpen = !discoverOpen"
        >
          Discover more
          <ChevronDown :size="16" aria-hidden="true" />
        </button>
        <div v-if="discoverOpen" id="discover-more" class="section-rows" data-testid="discover-more">
          <SupplyRow
            v-for="item in screen.discover_more"
            :key="item.suggestion_id"
            :item="item"
            :expanded="expandedRow === item.suggestion_id"
            :can-hide="canSave"
            @toggle="toggleRow(item.suggestion_id)"
            @open-rule="openSuggestion(item)"
            @hide="hide(item)"
          />
        </div>
      </section>

      <section v-if="store.hidden.length" class="recurring-section">
        <button
          type="button"
          class="section-toggle"
          :class="{ 'is-open': hiddenOpen }"
          :aria-expanded="hiddenOpen ? 'true' : 'false'"
          aria-controls="hidden-products"
          data-testid="hidden-toggle"
          @click="hiddenOpen = !hiddenOpen"
        >
          Hidden ({{ store.hidden.length }})
          <ChevronDown :size="16" aria-hidden="true" />
        </button>
        <div v-if="hiddenOpen" id="hidden-products" class="section-rows">
          <div v-for="item in store.hidden" :key="item.id" class="hidden-row" data-testid="hidden-row">
            <span class="hidden-name">{{ capitalize(item.label) }}</span>
            <button
              type="button"
              class="hidden-show"
              data-testid="hidden-show"
              :disabled="!canSave"
              :aria-label="`Show again: ${capitalize(item.label)}`"
              @click="save(() => store.showProduct(item.id))"
            >
              Show again
            </button>
          </div>
        </div>
      </section>
    </template>
  </div>

  <RuleSheet :open="sheetOpen" :source="sheetSource" @close="sheetOpen = false" />
</template>

<style scoped>
.recurring-header {
  display: flex;
  align-items: center;
  gap: 0.5rem;
}

.section-label {
  font-size: 0.6875rem;
  font-weight: 700;
  letter-spacing: 0.07em;
  text-transform: uppercase;
  color: var(--recurring);
}

.recurring-day {
  font-family: var(--font-num);
  font-size: 0.72rem;
  color: var(--text);
}

.recurring-age {
  margin-right: auto;
  font-size: 0.65rem;
  font-style: italic;
  color: var(--muted);
}

.recurring-notes {
  margin-top: 0.5rem;
  padding: 0.55rem 0.75rem;
  border: 1px solid var(--warning);
  border-radius: 10px;
  background: rgba(245, 158, 11, 0.07);
  font-size: 0.8rem;
  color: var(--warning);
}

.recurring-section {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 1.25rem;
}

.section-title {
  font-size: 0.6875rem;
  font-weight: 700;
  letter-spacing: 0.07em;
  text-transform: uppercase;
  color: var(--muted);
}

.section-rows {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.section-toggle {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  min-height: 44px;
  padding: 0 0.85rem;
  background: none;
  border: 1px solid var(--border);
  border-radius: 10px;
  color: var(--text);
  font-size: 0.9rem;
  cursor: pointer;
}

.section-toggle svg {
  color: var(--muted-2);
  transition: transform 0.15s ease;
}

.section-toggle.is-open svg {
  transform: rotate(180deg);
}

.hidden-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 0 0.85rem;
  border: 1px solid var(--border);
  border-radius: 10px;
}

.hidden-name {
  min-width: 0;
  font-size: 0.9rem;
  color: var(--muted);
  overflow-wrap: anywhere;
}

.hidden-show {
  flex-shrink: 0;
  min-height: 44px;
  padding: 0;
  background: none;
  border: none;
  color: var(--recurring);
  font-size: 0.8rem;
  font-weight: 600;
  cursor: pointer;
}

.hidden-show:disabled {
  opacity: 0.5;
  cursor: default;
}

.empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  margin-top: 0.75rem;
  padding: 3rem 1rem;
  background: var(--field);
  border: 1px dashed var(--border);
  border-radius: 12px;
}

.empty-icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 44px;
  height: 44px;
  margin-bottom: 0.75rem;
  border-radius: 50%;
  background: color-mix(in srgb, var(--recurring) 15%, transparent);
  color: var(--recurring);
}

.empty-title {
  margin-bottom: 0.25rem;
  font-size: 0.95rem;
  font-weight: 600;
}

.empty-subtitle {
  max-width: 240px;
  font-size: 0.82rem;
  color: var(--muted);
  text-align: center;
}

.skeleton-rows {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
  margin-top: 0.75rem;
}

.skeleton-row {
  height: 62px;
  background: var(--field);
  border: 1px solid var(--border);
  border-radius: 10px;
  animation: skeleton-pulse 1.4s ease-in-out infinite;
}

@keyframes skeleton-pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.4; }
}
</style>
