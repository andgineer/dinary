import { computed, onBeforeUnmount, onMounted, ref } from "vue";

/** A form value that follows its default until the user picks one. */
export function followingDefault(makeDefault) {
  const shown = ref(makeDefault());
  let picked = false;

  const value = computed({
    get: () => shown.value,
    set: (pick) => {
      picked = true;
      shown.value = pick;
    },
  });

  /** Returns whether the value changed. */
  function follow() {
    const before = shown.value;
    if (!picked) shown.value = makeDefault();
    return shown.value !== before;
  }

  /** Stops following, as if the user had picked the value shown. */
  function hold() {
    picked = true;
  }

  function restart() {
    picked = false;
    follow();
  }

  return { value, follow, hold, restart };
}

/** Calls back when the user returns to the app or to its window. */
export function onReturnToApp(callback) {
  onMounted(() => {
    document.addEventListener("visibilitychange", callback);
    window.addEventListener("focus", callback);
  });
  onBeforeUnmount(() => {
    document.removeEventListener("visibilitychange", callback);
    window.removeEventListener("focus", callback);
  });
}
