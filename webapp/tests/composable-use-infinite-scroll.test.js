import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount } from "@vue/test-utils";
import { defineComponent, h, nextTick, ref } from "vue";
import { useInfiniteScroll } from "../src/composables/useInfiniteScroll.js";

beforeEach(async () => {
  await allure.epic("Infrastructure");
  await allure.feature("Frontend");
  await allure.story("useInfiniteScroll");
});

let observer;

beforeEach(() => {
  observer = null;
  globalThis.IntersectionObserver = vi.fn((callback, options) => {
    observer = {
      observe: vi.fn(),
      disconnect: vi.fn(),
      options,
      enter: (isIntersecting = true) => callback([{ isIntersecting }]),
    };
    return observer;
  });
});

afterEach(() => {
  delete globalThis.IntersectionObserver;
});

function mountList({ canLoad = () => true } = {}) {
  const items = ref([1]);
  const loadNextPage = vi.fn();
  let scroll;
  const wrapper = mount(
    defineComponent({
      setup() {
        scroll = useInfiniteScroll({ items: () => items.value, canLoad, loadNextPage });
        return () => h("div", { ref: scroll.sentinel });
      },
    }),
  );
  return { wrapper, items, loadNextPage, start: scroll.start };
}

describe("useInfiniteScroll", () => {
  it("observes nothing until started", async () => {
    const { wrapper, items, start } = mountList();
    items.value = [];
    await nextTick();
    expect(observer).toBeNull();
    start();
    expect(observer.observe.mock.calls).toEqual([[wrapper.element]]);
    expect(observer.options).toEqual({ rootMargin: "120px" });
  });

  it("loads only when the sentinel is near and the list allows it", () => {
    let allowed = true;
    const { loadNextPage, start } = mountList({ canLoad: () => allowed });
    start();
    observer.enter(false);
    expect(loadNextPage).not.toHaveBeenCalled();
    observer.enter();
    expect(loadNextPage).toHaveBeenCalledOnce();
    allowed = false;
    observer.enter();
    expect(loadNextPage).toHaveBeenCalledOnce();
  });

  it("does not load offline", () => {
    const { loadNextPage, start } = mountList();
    start();
    window.dispatchEvent(new Event("offline"));
    observer.enter();
    expect(loadNextPage).not.toHaveBeenCalled();
    window.dispatchEvent(new Event("online"));
    observer.enter();
    expect(loadNextPage).toHaveBeenCalledOnce();
  });

  it("observes the sentinel again when the list changes and stops on unmount", async () => {
    const { wrapper, items, start } = mountList();
    start();
    items.value = [1, 2];
    await nextTick();
    expect(observer.disconnect).toHaveBeenCalledTimes(1);
    expect(observer.observe).toHaveBeenCalledTimes(2);
    wrapper.unmount();
    expect(observer.disconnect).toHaveBeenCalledTimes(2);
  });

  it("does nothing when started after unmount or without browser support", () => {
    const { wrapper, start } = mountList();
    wrapper.unmount();
    start();
    expect(observer).toBeNull();

    delete globalThis.IntersectionObserver;
    expect(() => mountList().start()).not.toThrow();
  });
});
