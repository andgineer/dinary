import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { setActivePinia, createPinia } from "pinia";
import { flushQueue, _resetForTest as resetFlush } from "../src/composables/flushQueue.js";
import { useQueueStore, _resetForTest as resetQueueStore } from "../src/stores/queue.js";
import { useCatalogStore } from "../src/stores/catalog.js";
import { useAnalyticsStore } from "../src/stores/analytics.js";
import { useLastSavedStore } from "../src/stores/lastSaved.js";
import { useToastStore } from "../src/stores/toast.js";
import { useRecurringStore } from "../src/stores/recurring.js";
import { useCommentsStore } from "../src/stores/comments.js";
import * as expensesApi from "../src/api/expenses.js";
import * as catalogApi from "../src/api/catalog.js";
import * as swHealth from "../src/composables/swHealth.js";
import { ServerUnreachable } from "../src/api/serverReach.js";

beforeEach(async () => {
  await allure.epic("Expenses");
  await allure.feature("Frontend");
  await allure.story("flushQueue");
});

async function resetQueueDb() {
  await resetQueueStore();
  await new Promise((resolve) => {
    const del = indexedDB.deleteDatabase("dinary-v2");
    del.onsuccess = del.onerror = del.onblocked = () => resolve();
    setTimeout(resolve, 1000);
  });
}

beforeEach(async () => {
  localStorage.clear();
  setActivePinia(createPinia());
  resetFlush();
  await resetQueueDb();
  vi.spyOn(catalogApi, "fetchCatalog").mockResolvedValue({
    catalog_version: -1,
    category_groups: [],
    categories: [],
    events: [],
    tags: [],
  });
});

afterEach(async () => {
  vi.restoreAllMocks();
  await resetQueueDb();
});

describe("flushQueue", () => {
  it("sends every queued item via postExpense and removes them from the queue", async () => {
    const queue = useQueueStore();
    await queue.enqueue({ amount: 1, currency: "RSD", category_id: 10, date: "2026-05-04" });
    await queue.enqueue({ amount: 2, currency: "RSD", category_id: 10, date: "2026-05-04" });

    const post = vi.spyOn(expensesApi, "postExpense").mockResolvedValue({ catalog_version: 5 });

    await flushQueue();

    expect(post).toHaveBeenCalledTimes(2);
    expect(queue.items).toHaveLength(0);
  });

  it("drops legacy items that have no category_id", async () => {
    const queue = useQueueStore();
    await queue.enqueue({ amount: 1, currency: "RSD", date: "2026-05-04" });
    const post = vi.spyOn(expensesApi, "postExpense");
    await flushQueue();
    expect(post).not.toHaveBeenCalled();
    expect(queue.items).toHaveLength(0);
  });

  it("removes the item on 409 (server already recorded)", async () => {
    const queue = useQueueStore();
    await queue.enqueue({ amount: 1, currency: "RSD", category_id: 10, date: "2026-05-04" });

    vi.spyOn(expensesApi, "postExpense").mockRejectedValue(
      Object.assign(new Error("conflict"), { status: 409 }),
    );

    await flushQueue();
    expect(queue.items).toHaveLength(0);
  });

  it("stops the sweep on 401 and keeps remaining items", async () => {
    const queue = useQueueStore();
    await queue.enqueue({ amount: 1, currency: "RSD", category_id: 10, date: "2026-05-04" });
    await queue.enqueue({ amount: 2, currency: "RSD", category_id: 10, date: "2026-05-04" });

    vi.spyOn(expensesApi, "postExpense").mockRejectedValueOnce(
      Object.assign(new Error("auth"), { status: 401 }),
    );
    await flushQueue();
    expect(queue.items.length).toBeGreaterThanOrEqual(2);
  });

  it("stops the sweep on a transient error and records lastFlushError", async () => {
    const queue = useQueueStore();
    await queue.enqueue({ amount: 1, currency: "RSD", category_id: 10, date: "2026-05-04" });
    await queue.enqueue({ amount: 2, currency: "RSD", category_id: 10, date: "2026-05-04" });

    const err = new Error("network down");
    vi.spyOn(expensesApi, "postExpense").mockRejectedValue(err);

    await flushQueue();
    expect(queue.items).toHaveLength(2);
    expect(queue.lastFlushError?.message).toBe("network down");
  });

  it("re-fetches the catalog when the server returns a newer catalog_version", async () => {
    const queue = useQueueStore();
    const catalog = useCatalogStore();
    catalog.replaceSnapshot({
      catalog_version: 1,
      category_groups: [],
      categories: [],
      events: [],
      tags: [],
    });
    await queue.enqueue({ amount: 1, currency: "RSD", category_id: 10, date: "2026-05-04" });

    vi.spyOn(expensesApi, "postExpense").mockResolvedValue({ catalog_version: 5 });
    const fetchCatalog = vi
      .spyOn(catalogApi, "fetchCatalog")
      .mockResolvedValue({
        catalog_version: 5,
        category_groups: [],
        categories: [],
        events: [],
        tags: [],
      });

    await flushQueue();
    expect(fetchCatalog).toHaveBeenCalled();
    expect(catalog.catalogVersion).toBe(5);
  });

  it("is reentrant-safe: a second flushQueue while one is in flight is a no-op", async () => {
    const queue = useQueueStore();
    await queue.enqueue({ amount: 1, currency: "RSD", category_id: 10, date: "2026-05-04" });

    const post = vi.spyOn(expensesApi, "postExpense").mockImplementation(
      () => new Promise((resolve) => setTimeout(() => resolve({}), 50)),
    );

    const a = flushQueue();
    const b = flushQueue();
    await Promise.all([a, b]);
    expect(post).toHaveBeenCalledTimes(1);
  });

  it("does not mark the llm or review stores dirty (only receipt sends do)", async () => {
    const queue = useQueueStore();
    await queue.enqueue({ amount: 1, currency: "RSD", category_id: 10, date: "2026-05-04" });

    vi.spyOn(expensesApi, "postExpense").mockResolvedValue({ catalog_version: 1 });
    const { useLlmStore } = await import("../src/stores/llm.js");
    const { useReviewStore } = await import("../src/stores/review.js");
    const llmSpy = vi.spyOn(useLlmStore(), "markDirty");
    const reviewSpy = vi.spyOn(useReviewStore(), "markDirty");

    await flushQueue();

    expect(llmSpy).not.toHaveBeenCalled();
    expect(reviewSpy).not.toHaveBeenCalled();
  });

  it("marks analytics dirty after a successful send", async () => {
    const queue = useQueueStore();
    await queue.enqueue({ amount: 1, currency: "RSD", category_id: 10, date: "2026-05-04" });
    vi.spyOn(expensesApi, "postExpense").mockResolvedValue({});
    const spy = vi.spyOn(useAnalyticsStore(), "markDirty");

    await flushQueue();

    expect(spy).toHaveBeenCalled();
  });

  it("marks recurring dirty and the shown expense synced, on success and on 409", async () => {
    const queue = useQueueStore();
    const sent = await queue.enqueue({ amount: 1, currency: "RSD", category_id: 10, date: "2026-05-04" });
    const conflicting = await queue.enqueue({ amount: 2, currency: "RSD", category_id: 10, date: "2026-05-04" });
    vi.spyOn(expensesApi, "postExpense")
      .mockResolvedValueOnce({})
      .mockRejectedValueOnce(Object.assign(new Error("conflict"), { status: 409 }));
    const synced = vi.spyOn(useLastSavedStore(), "markSynced");

    await flushQueue();

    expect(synced.mock.calls).toEqual([[sent], [conflicting]]);
    expect(useRecurringStore().dirtyFlag).toBe(true);
  });

  it("does not mark recurring dirty or anything synced when nothing was sent", async () => {
    const queue = useQueueStore();
    await queue.enqueue({ amount: 1, currency: "RSD", category_id: 10, date: "2026-05-04" });
    vi.spyOn(expensesApi, "postExpense").mockRejectedValue(new TypeError("offline"));
    const synced = vi.spyOn(useLastSavedStore(), "markSynced");

    await flushQueue();

    expect(synced).not.toHaveBeenCalled();
    expect(useRecurringStore().dirtyFlag).toBe(false);
  });

  it("marks the comment suggestions dirty only after a successful send", async () => {
    const queue = useQueueStore();
    await queue.enqueue({ amount: 1, currency: "RSD", category_id: 10, date: "2026-05-04" });
    const post = vi.spyOn(expensesApi, "postExpense").mockRejectedValueOnce(new TypeError("offline"));

    await flushQueue();
    expect(useCommentsStore().dirtyFlag).toBe(false);

    post.mockResolvedValueOnce({});
    await flushQueue();
    expect(useCommentsStore().dirtyFlag).toBe(true);
  });

  it("does not mark analytics dirty when nothing was sent", async () => {
    const queue = useQueueStore();
    await queue.enqueue({ amount: 1, currency: "RSD", category_id: 10, date: "2026-05-04" });
    vi.spyOn(expensesApi, "postExpense").mockRejectedValue(new TypeError("offline"));
    const spy = vi.spyOn(useAnalyticsStore(), "markDirty");

    await flushQueue();

    expect(spy).not.toHaveBeenCalled();
  });

  it("calls reportNetworkSuccess after a successful send", async () => {
    const queue = useQueueStore();
    await queue.enqueue({ amount: 1, currency: "RSD", category_id: 10, date: "2026-05-04" });
    vi.spyOn(expensesApi, "postExpense").mockResolvedValue({});
    const spy = vi.spyOn(swHealth, "reportNetworkSuccess");

    await flushQueue();

    expect(spy).toHaveBeenCalled();
  });

  it("calls reportNetworkFailure when the server cannot be reached", async () => {
    const queue = useQueueStore();
    await queue.enqueue({ amount: 1, currency: "RSD", category_id: 10, date: "2026-05-04" });
    vi.spyOn(expensesApi, "postExpense").mockRejectedValue(new ServerUnreachable("unreachable"));
    const spy = vi.spyOn(swHealth, "reportNetworkFailure");

    await flushQueue();

    expect(spy).toHaveBeenCalled();
  });

  it.each(["no-answer", "app-down", "offline"])(
    "leaves the service worker alone when the failure is %s",
    async (kind) => {
      const queue = useQueueStore();
      await queue.enqueue({ amount: 1, currency: "RSD", category_id: 10, date: "2026-05-04" });
      vi.spyOn(expensesApi, "postExpense").mockRejectedValue(new ServerUnreachable(kind));
      const spy = vi.spyOn(swHealth, "reportNetworkFailure");

      await flushQueue();

      expect(spy).not.toHaveBeenCalled();
    },
  );

  it("does not call reportNetworkFailure on HTTP errors", async () => {
    const queue = useQueueStore();
    await queue.enqueue({ amount: 1, currency: "RSD", category_id: 10, date: "2026-05-04" });
    vi.spyOn(expensesApi, "postExpense").mockRejectedValue(
      Object.assign(new Error("server error"), { status: 500 }),
    );
    const spy = vi.spyOn(swHealth, "reportNetworkFailure");

    await flushQueue();

    expect(spy).not.toHaveBeenCalled();
  });

  it("sends again after the queue could not be read once", async () => {
    const queue = useQueueStore();
    const shown = await queue.enqueue({ amount: 1, currency: "RSD", category_id: 10, date: "2026-05-04" });
    useLastSavedStore().record(
      {
        client_expense_id: shown,
        expense_datetime: "2026-05-04T12:00:00+01:00",
        amount: 1,
        currency: "RSD",
        category_id: 10,
        category_name: "cafe",
      },
      { synced: false },
    );
    queue.items = [];
    const post = vi.spyOn(expensesApi, "postExpense").mockResolvedValue({});
    vi.spyOn(queue, "refresh").mockRejectedValueOnce(new Error("storage failed"));

    await flushQueue();
    expect(post).not.toHaveBeenCalled();
    expect(queue.lastFlushError?.message).toBe("storage failed");
    expect(useLastSavedStore().expense.synced).toBe(false);

    await flushQueue();
    expect(post).toHaveBeenCalledTimes(1);
    expect(queue.items).toHaveLength(0);
    expect(queue.lastFlushError).toBeNull();
  });

  it("keeps an entry rejected with 422 and sends the ones after it", async () => {
    const queue = useQueueStore();
    const rejected = await queue.enqueue({ amount: 1, category_id: 10, tag_ids: [200], date: "2026-05-04" });
    const valid = await queue.enqueue({ amount: 2, category_id: 11, date: "2026-05-04" });
    const [{ id }] = queue.items;
    const post = vi.spyOn(expensesApi, "postExpense").mockImplementation(async (body) => {
      if (body.client_expense_id === rejected) {
        throw Object.assign(new Error("Hidden category_id: 10"), { status: 422 });
      }
      return {};
    });
    const toast = vi.spyOn(useToastStore(), "show");

    await flushQueue();

    expect(post.mock.calls.map(([body]) => body.client_expense_id)).toEqual([rejected, valid]);
    await queue.refresh();
    expect(queue.items).toHaveLength(1);
    expect(queue.items[0]).toMatchObject({
      id,
      client_expense_id: rejected,
      amount: 1,
      tag_ids: [200],
      send_error: "Hidden category_id: 10",
    });
    expect(toast.mock.calls).toEqual([["Expense rejected: Hidden category_id: 10", "error"]]);
  });

  it("announces a rejected entry once, also after the app reloads, and keeps its latest error", async () => {
    const queue = useQueueStore();
    await queue.enqueue({ amount: 1, category_id: 10, date: "2026-05-04" });
    const reject = (message) => Object.assign(new Error(message), { status: 422 });
    const post = vi.spyOn(expensesApi, "postExpense").mockRejectedValue(reject("first"));
    await flushQueue();

    await resetQueueStore();
    setActivePinia(createPinia());
    const toast = vi.spyOn(useToastStore(), "show");
    post.mockRejectedValue(reject("second"));
    await flushQueue();

    expect(post).toHaveBeenCalledTimes(2);
    expect(toast).not.toHaveBeenCalled();
    expect(useQueueStore().items[0].send_error).toBe("second");

    post.mockResolvedValue({});
    await flushQueue();
    expect(useQueueStore().items).toHaveLength(0);
  });

  it.each([
    ["an expired session", { status: 401 }],
    ["a network failure", {}],
    ["a server error", { status: 500 }],
  ])("stops the sweep on %s", async (_name, fields) => {
    const queue = useQueueStore();
    await queue.enqueue({ amount: 1, category_id: 10, date: "2026-05-04" });
    await queue.enqueue({ amount: 2, category_id: 10, date: "2026-05-04" });
    const post = vi
      .spyOn(expensesApi, "postExpense")
      .mockRejectedValue(Object.assign(new Error("stop"), fields));

    await flushQueue();

    expect(post).toHaveBeenCalledTimes(1);
    expect(queue.items).toHaveLength(2);
    expect(queue.items[0].send_error).toBeUndefined();
  });

  it("continues after a 409", async () => {
    const queue = useQueueStore();
    await queue.enqueue({ amount: 1, category_id: 10, date: "2026-05-04" });
    await queue.enqueue({ amount: 2, category_id: 10, date: "2026-05-04" });
    const post = vi
      .spyOn(expensesApi, "postExpense")
      .mockRejectedValueOnce(Object.assign(new Error("conflict"), { status: 409 }))
      .mockResolvedValueOnce({});

    await flushQueue();

    expect(post).toHaveBeenCalledTimes(2);
    expect(queue.items).toHaveLength(0);
  });
});

describe("flushQueue while the user changes a rejected entry", () => {
  const answer = {};

  // Two entries, and a server that answers only when told to.
  async function startSweep() {
    const queue = useQueueStore();
    await queue.enqueue({ amount: 1, category_id: 10, date: "2026-05-04", send_error: "old" });
    await queue.enqueue({ amount: 2, category_id: 10, date: "2026-05-04", send_error: "old" });
    const post = vi.spyOn(expensesApi, "postExpense").mockImplementation(
      () => new Promise((resolve, reject) => Object.assign(answer, { resolve, reject })),
    );
    const sweep = flushQueue();
    await vi.waitFor(() => expect(post).toHaveBeenCalledTimes(1));
    return { queue, post, sweep, first: queue.items[0], second: queue.items[1] };
  }
  const rejection = () => Object.assign(new Error("old"), { status: 422 });

  it("sends the corrected values of an entry it has not reached yet, once", async () => {
    const { queue, post, sweep, second } = await startSweep();
    await queue.correct(second.id, { amount: 20 });
    answer.reject(rejection());
    await vi.waitFor(() => expect(post).toHaveBeenCalledTimes(2));
    expect(post.mock.calls[1][0]).toMatchObject({
      amount: 20,
      client_expense_id: second.client_expense_id,
    });
    answer.resolve({});
    await sweep;
    expect(queue.items.map((i) => i.amount)).toEqual([1]);
  });

  it("does not send an entry discarded before its turn", async () => {
    const { queue, post, sweep, second } = await startSweep();
    await queue.discard(second.id);
    answer.reject(rejection());
    await sweep;
    expect(post).toHaveBeenCalledTimes(1);
    expect(queue.items.map((i) => i.amount)).toEqual([1]);
  });

  it("tells a correction that the entry was sent while it waited", async () => {
    const { queue, sweep, first, second } = await startSweep();
    await queue.discard(second.id);
    const corrected = queue.correct(first.id, { amount: 10 });
    answer.resolve({});
    expect(await corrected).toBe(false);
    await sweep;
    expect(queue.items).toEqual([]);
  });

  it("sends a correction of the entry being rejected right after the sweep", async () => {
    const { queue, post, sweep, first, second } = await startSweep();
    await queue.discard(second.id);
    void queue.correct(first.id, { amount: 10 }).then(() => flushQueue({ again: true }));
    answer.reject(rejection());
    await vi.waitFor(() => expect(post).toHaveBeenCalledTimes(2));
    expect(post.mock.calls[1][0].amount).toBe(10);
    answer.resolve({});
    await sweep;
    await vi.waitFor(() => expect(queue.items).toEqual([]));
  });

  it("runs once more when asked during a sweep", async () => {
    const { queue, post, sweep, second } = await startSweep();
    await queue.discard(second.id);
    await flushQueue({ again: true });
    answer.reject(rejection());
    await vi.waitFor(() => expect(post).toHaveBeenCalledTimes(2));
    answer.resolve({});
    await sweep;
    expect(post).toHaveBeenCalledTimes(2);
    expect(queue.items).toEqual([]);
  });
});
