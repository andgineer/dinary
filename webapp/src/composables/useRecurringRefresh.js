import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRecurringStore } from "../stores/recurring.js";
import { useOnline } from "./useOnline.js";

// The server needs seconds to take a change into account. It is asked a few times, then left alone.
export const RETRY_DELAYS_MS = [3_000, 6_000, 12_000, 24_000, 48_000];

/** Keeps the Recurring lists current, for the open screen and for the badge on its tab. */
export function useRecurringRefresh() {
  const store = useRecurringStore();
  const { isOnline } = useOnline();
  const failed = ref(false);
  let timer = null;
  let attempt = 0;
  let mounted = false;

  async function run(load) {
    clearTimeout(timer);
    const seen = store.changes;
    try {
      await load();
      failed.value = false;
    } catch {
      failed.value = true;
      return;
    }
    if (!mounted || attempt >= RETRY_DELAYS_MS.length) return;
    if (store.refreshPending || store.changes !== seen) {
      clearTimeout(timer);
      timer = setTimeout(runInBackground, RETRY_DELAYS_MS[attempt]);
      attempt += 1;
    }
  }

  function runInBackground() {
    if (!isOnline.value || document.visibilityState === "hidden") return undefined;
    return run(store.loadIfNeeded);
  }

  function restart() {
    attempt = 0;
    return runInBackground();
  }

  /** Reload on the user's request, also when the offline flag may be stuck. */
  async function refresh() {
    attempt = 0;
    await run(store.load);
    if (!failed.value) window.dispatchEvent(new Event("online"));
  }

  watch([isOnline, () => store.changes], restart);

  onMounted(() => {
    mounted = true;
    document.addEventListener("visibilitychange", restart);
    void restart();
  });

  onBeforeUnmount(() => {
    mounted = false;
    clearTimeout(timer);
    document.removeEventListener("visibilitychange", restart);
  });

  return { isOnline, failed, refresh };
}
