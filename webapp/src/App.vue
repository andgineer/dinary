<script setup>
import { computed, onMounted, onBeforeUnmount, ref, watch } from "vue";
import { Clock } from "@lucide/vue";
import QueueModal from "./components/QueueModal.vue";
import TemplateSwitchSheet from "./components/TemplateSwitchSheet.vue";
import HeaderSegmented from "./components/HeaderSegmented.vue";
import AddView from "./views/AddView.vue";
import IncomeView from "./views/IncomeView.vue";
import ReviewView from "./views/ReviewView.vue";
import RecurringView from "./views/RecurringView.vue";
import AnalyticsView from "./views/AnalyticsView.vue";
import LLMView from "./views/LLMView.vue";
import OnboardingTemplate from "./views/OnboardingTemplate.vue";
import { useQueueStore } from "./stores/queue.js";
import { useReceiptQueueStore } from "./stores/receiptQueue.js";
import { useToastStore } from "./stores/toast.js";
import { useReviewStore } from "./stores/review.js";
import { useRecurringStore } from "./stores/recurring.js";
import { useCatalogStore } from "./stores/catalog.js";
import { useCategoryTemplateStore } from "./stores/categoryTemplate.js";
import { flushQueue } from "./composables/flushQueue.js";
import { flushReceiptQueue } from "./composables/flushReceiptQueue.js";
import { useOnline } from "./composables/useOnline.js";
import { useKeyboardVisible } from "./composables/useKeyboardVisible.js";
import { RECONNECT_DELAY_MS } from "./composables/reconnect.js";
import { useRecurringRefresh } from "./composables/useRecurringRefresh.js";

const APP_VERSION =
  typeof __APP_VERSION__ !== "undefined" ? __APP_VERSION__ : "dev";

const isDev = import.meta.env.VITE_DEV_MODE === "true";

const queue = useQueueStore();
const receiptQueue = useReceiptQueueStore();
const toast = useToastStore();
const reviewStore = useReviewStore();
const recurringStore = useRecurringStore();
// Keeps the Recurring tab's badge right without opening the screen.
useRecurringRefresh();
const catalogStore = useCatalogStore();
const templateStore = useCategoryTemplateStore();

const { isOnline } = useOnline();
const { keyboardBottom } = useKeyboardVisible();
const tab = ref("add"); // 'add' | 'review' | 'recurring' | 'analytics' | 'income' | 'llm'

const offlineMessage = computed(() => {
  if (tab.value === "add") return "Offline — expenses will be queued";
  if (tab.value === "income") return "Offline — incomes can't be added or edited";
  return "Offline — changes not available";
});
const queueModalOpen = ref(false);

const queueCount = computed(() => queue.items.length + receiptQueue.items.length);
const [RELEASE, COMMIT] = `v${APP_VERSION}`.split(/(?=\+)/);
const showReviewBadge = computed(() => {
  const q = reviewStore.receiptsQueue;
  return reviewStore.dirtyFlag
    || reviewStore.doubtfulCount > 0
    || q.pending > 0
    || q.in_progress > 0
    || q.sleeping > 0
    || q.poisoned > 0;
});

// Screen gating. A null active template is authoritative: show onboarding.
// Otherwise render the app when we know a template code, or when the code
// is still unknown but a catalog snapshot is cached — the latter lets a
// returning install render offline instead of hanging on a blank screen
// while the active-template fetch is in flight or has failed offline.
const showOnboarding = computed(() => templateStore.activeTemplate === null);
const showApp = computed(
  () =>
    typeof templateStore.activeTemplate === "string"
    || (templateStore.activeTemplate === undefined && catalogStore.snapshot != null),
);

let _reconnectTimer = null;
watch(isOnline, (online) => {
  if (online) {
    clearTimeout(_reconnectTimer);
    _reconnectTimer = setTimeout(() => {
      void flushQueue();
      void flushReceiptQueue();
      if (reviewStore.dirtyFlag) void reviewStore.loadIfNeeded();
    }, RECONNECT_DELAY_MS);
  }
});

async function init() {
  void templateStore.initActiveTemplate();
  // A failed read must not hold up the other queue; every sweep reads its queue again.
  await Promise.allSettled([queue.refresh(), receiptQueue.refresh()]);
  if (isOnline.value) {
    void flushQueue();
    void flushReceiptQueue();
    if (reviewStore.dirtyFlag) void reviewStore.loadIfNeeded();
  }
}

function handleVisibilityChange() {
  if (document.visibilityState !== "visible" || !navigator.onLine) return;
  if (!isOnline.value) window.dispatchEvent(new Event("online"));
  if (reviewStore.dirtyFlag) void reviewStore.loadIfNeeded();
  void catalogStore.loadIfNeeded();
}

let _retryTimerId = null;
function startRetryTimer() {
  _retryTimerId = setInterval(() => {
    if (isOnline.value) {
      void flushQueue();
      void flushReceiptQueue();
    }
  }, 30_000);
}

function stopRetryTimer() {
  if (_retryTimerId) {
    clearInterval(_retryTimerId);
    _retryTimerId = null;
  }
}

onMounted(() => {
  void init();
  startRetryTimer();
  document.addEventListener("visibilitychange", handleVisibilityChange);
});

onBeforeUnmount(() => {
  stopRetryTimer();
  clearTimeout(_reconnectTimer);
  document.removeEventListener("visibilitychange", handleVisibilityChange);
});
</script>

<template>
  <OnboardingTemplate v-if="showOnboarding" />
  <template v-else-if="showApp">
    <div v-if="isDev" class="dev-banner">DEV MODE</div>
    <header class="app-header">
      <div class="header-row">
        <h1>
          Dinary
          <span class="header-version">{{ RELEASE }}<template v-if="COMMIT"><wbr>{{ COMMIT }}</template></span>
        </h1>
        <HeaderSegmented
          v-model:tab="tab"
          class="header-tabs"
          :show-badge="showReviewBadge"
          :show-recurring-badge="recurringStore.hasMissedPayment"
        />
      </div>
      <button
        v-if="queueCount > 0"
        type="button"
        class="queue-strip"
        :aria-label="`${queueCount} receipts queued`"
        data-testid="queue-strip"
        @click="queueModalOpen = true"
      >
        <Clock :size="13" aria-hidden="true" />
        <span><b>{{ queueCount }}</b> receipts queued</span>
        <span class="queue-strip-hint">tap to review →</span>
      </button>
      <div v-if="templateStore.showSetNudge" class="nudge-strip" data-testid="nudge-strip">
        <span>You often add categories outside your set.</span>
        <button
          type="button"
          class="nudge-action"
          data-testid="nudge-switch-btn"
          @click="templateStore.openSwitch(); templateStore.setSetNudge(false)"
        >
          Switch category set
        </button>
        <button
          type="button"
          class="nudge-dismiss"
          aria-label="Dismiss"
          data-testid="nudge-dismiss-btn"
          @click="templateStore.setSetNudge(false)"
        >
          ✕
        </button>
      </div>
      <div v-if="!isOnline" class="offline-notice" role="status">{{ offlineMessage }}</div>
    </header>

    <main class="app-main" :style="{ '--kb-inset': keyboardBottom + 'px' }">
      <AddView v-if="tab === 'add'" />
      <ReviewView v-else-if="tab === 'review'" />
      <RecurringView v-else-if="tab === 'recurring'" />
      <AnalyticsView v-else-if="tab === 'analytics'" />
      <IncomeView v-else-if="tab === 'income'" />
      <LLMView v-else-if="tab === 'llm'" />
    </main>
  </template>
  <template v-else>
    <!-- Active template not yet resolved and no cached catalog to fall back
         on — render nothing to avoid a flash of either the onboarding screen
         or the main app. -->
  </template>

  <QueueModal :open="queueModalOpen" @close="queueModalOpen = false" />
  <TemplateSwitchSheet />

  <div
    class="toast"
    :class="{
      show: toast.visible,
      success: toast.type === 'success',
      error: toast.type === 'error',
      info: toast.type === 'info',
    }"
    role="status"
    aria-live="polite"
    @click="toast.hide()"
  >
    <span class="toast-icon" aria-hidden="true">{{
      toast.type === 'success' ? '✓' : toast.type === 'error' ? '✕' : 'ℹ'
    }}</span>
    {{ toast.message }}
  </div>
</template>

<style scoped>
.dev-banner {
  flex: none;
  background: #f59e0b;
  color: #000;
  text-align: center;
  font-size: 1rem;
  font-weight: 700;
  padding: 6px 0;
  line-height: 1.4;
}

.app-header {
  background: var(--surface);
  display: flex;
  flex-direction: column;
  border-bottom: 1px solid var(--surface-2);
  position: sticky;
  top: 0;
  z-index: 10;
}

.header-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  padding: 0.9rem 1rem;
}

.app-header h1 {
  font-size: 1.25rem;
  font-weight: 600;
  white-space: nowrap;
}

.header-version {
  font-size: 0.7rem;
  font-weight: 400;
  color: var(--text-muted);
  margin-left: 0.35rem;
  cursor: pointer;
}

/* Six tabs leave no room beside the brand, so the version goes under it. */
@media (max-width: 439px) {
  .app-header h1 {
    line-height: 1.1;
  }

  .header-version {
    display: block;
    margin-left: 0;
    white-space: normal;
  }

  /* The version wraps before its commit part; the tabs are already at their smallest. */
  .header-tabs {
    flex-shrink: 0;
  }
}

.queue-strip {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 0.5rem 1rem;
  background: rgba(245, 158, 11, 0.12);
  border: none;
  border-top: 1px solid rgba(245, 158, 11, 0.25);
  color: var(--warning);
  font-size: 0.78rem;
  font-family: inherit;
  cursor: pointer;
  text-align: left;
}

.queue-strip b {
  font-variant-numeric: tabular-nums;
  font-weight: 700;
}

.queue-strip-hint {
  margin-left: auto;
  font-size: 0.72rem;
  opacity: 0.85;
}

.nudge-strip {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 0.5rem 1rem;
  background: rgba(91, 141, 239, 0.12);
  border-top: 1px solid rgba(91, 141, 239, 0.25);
  color: var(--text);
  font-size: 0.78rem;
}

.nudge-action {
  margin-left: auto;
  flex-shrink: 0;
  padding: 0.3rem 0.6rem;
  background: var(--accent);
  border: none;
  border-radius: 7px;
  color: #fff;
  font-size: 0.75rem;
  font-weight: 600;
  cursor: pointer;
  width: auto;
}

.nudge-dismiss {
  flex-shrink: 0;
  background: none;
  border: none;
  color: var(--muted);
  cursor: pointer;
  padding: 0.25rem;
  width: auto;
  display: flex;
  align-items: center;
}

.offline-notice {
  text-align: center;
  font-size: 0.8rem;
  color: var(--warning);
  padding: 0.3rem 1.25rem 0.4rem;
  border-top: 1px solid var(--warning);
  background: color-mix(in srgb, var(--warning) 10%, transparent);
}

.app-main {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  -webkit-overflow-scrolling: touch;
  padding: 1.25rem;
  padding-bottom: calc(5rem + env(safe-area-inset-bottom, 0px) + var(--kb-inset, 0px));
  max-width: 480px;
  width: 100%;
  margin: 0 auto;
}

@media (min-width: 600px) {
  .app-main {
    padding: 2rem;
    padding-bottom: calc(5rem + env(safe-area-inset-bottom, 0px) + var(--kb-inset, 0px));
  }
}
</style>
