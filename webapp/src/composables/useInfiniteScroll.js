import { onBeforeUnmount, ref, watch } from "vue";
import { useOnline } from "./useOnline.js";

/** Loads the next page when `sentinel`, placed after the list, comes near the viewport. */
export function useInfiniteScroll({ items, canLoad, loadNextPage }) {
  const { isOnline } = useOnline();
  const sentinel = ref(null);
  let observer = null;

  function start() {
    if (typeof IntersectionObserver === "undefined" || !sentinel.value) return;
    observer = new IntersectionObserver(
      (entries) => {
        if (entries[0].isIntersecting && isOnline.value && canLoad()) loadNextPage();
      },
      { rootMargin: "120px" },
    );
    observer.observe(sentinel.value);
  }

  // An observer reports only changes, so a sentinel that stays on screen while its list
  // shrinks or ends short would never ask for the next page.
  watch(items, () => {
    if (!observer) return;
    observer.disconnect();
    observer.observe(sentinel.value);
  });

  onBeforeUnmount(() => observer?.disconnect());

  return { sentinel, start };
}
