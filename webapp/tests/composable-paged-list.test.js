import { beforeEach, describe, expect, it } from "vitest";
import { flushPromises } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { usePagedList } from "../src/composables/usePagedList.js";

beforeEach(async () => {
  await allure.epic("Platform");
  await allure.feature("Frontend");
  await allure.story("Paged list");
  setActivePinia(createPinia());
});

function setup(options = {}) {
  const calls = [];
  const list = usePagedList({
    fetchPage: ({ page }) =>
      new Promise((resolve, reject) => calls.push({ page, resolve, reject })),
    loadError: "failed",
    ...options,
  });
  return { calls, list };
}

const ids = (list) => list.items.value.map((row) => row.id);
const answer = (rowIds, more) => ({ items: rowIds.map((id) => ({ id })), has_more: more });

describe("usePagedList", () => {
  it("keeps the rows during a reload and ignores a request for more", async () => {
    const { calls, list } = setup({ cached: { items: [{ id: 1 }, { id: 2 }], page: 2, hasMore: true } });

    const reload = list.reload();
    await list.loadNextPage();
    expect(calls.map((c) => c.page)).toEqual([1]);
    expect(ids(list)).toEqual([1, 2]);

    calls[0].resolve(answer([3], true));
    expect(await reload).toBe(true);
    expect(ids(list)).toEqual([3]);
    expect(list.page.value).toBe(1);
  });

  it("drops a next page that was loading when a reload started", async () => {
    const { calls, list } = setup({ cached: { items: [{ id: 1 }], page: 1, hasMore: true } });
    const more = list.loadNextPage();
    const reload = list.reload();
    calls[1].resolve(answer([5], false));
    await reload;
    calls[0].resolve(answer([6], true));
    await more;
    expect(ids(list)).toEqual([5]);
    expect(list.hasMore.value).toBe(false);
  });

  it("does not report a failure of a reload that a newer one replaced", async () => {
    const { calls, list } = setup();
    const first = list.reload();
    const second = list.reload();
    calls[0].reject(new Error("late"));
    expect(await first).toBe(true);
    expect(list.loading.value).toBe(true);
    calls[1].reject(new Error("offline"));
    expect(await second).toBe(false);
    expect(list.loading.value).toBe(false);
  });

  it("lets a reset during a reload win", async () => {
    const { calls, list } = setup({ cached: { items: [{ id: 1 }], page: 1, hasMore: false } });
    const reload = list.reload();
    list.reset();
    calls[0].resolve(answer([1], false));
    await reload;
    expect(ids(list)).toEqual([]);
    expect(list.page.value).toBe(0);
  });

  it("reports a load that ran at any time during a write", async () => {
    const { calls, list } = setup();
    const quiet = list.watchLoads();
    expect(quiet()).toBe(true);

    const load = list.loadNextPage();
    const startedDuringLoad = list.watchLoads();
    calls[0].resolve(answer([1], false));
    await load;
    await flushPromises();
    expect(quiet()).toBe(false);
    expect(startedDuringLoad()).toBe(false);
  });

  it("applies the page state and side effects before the page is persisted", async () => {
    const saved = [];
    const seen = [];
    const { calls, list } = setup({
      onPage: (data, page) => seen.push([data.extra, page]),
      persist: () => saved.push([list.page.value, seen.length]),
    });
    const load = list.loadNextPage();
    calls[0].resolve({ ...answer([1], false), extra: "x" });
    await load;
    expect(seen).toEqual([["x", 1]]);
    expect(saved).toEqual([[1, 1]]);
  });
});
