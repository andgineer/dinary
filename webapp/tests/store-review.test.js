import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { flushPromises } from "@vue/test-utils";
import { setActivePinia, createPinia } from "pinia";
import { useReviewStore } from "../src/stores/review.js";
import { useLlmStore } from "../src/stores/llm.js";
import { useAnalyticsStore } from "../src/stores/analytics.js";
import { useLastSavedStore } from "../src/stores/lastSaved.js";
import { useRecurringStore } from "../src/stores/recurring.js";
import * as expenseCorrections from "../src/api/expenseCorrections.js";
import * as reviewApi from "../src/api/review.js";
import * as expensesApi from "../src/api/expenses.js";
import * as receiptsApi from "../src/api/receipts.js";
import * as llmApi from "../src/api/adminLlm.js";
import { useCatalogStore } from "../src/stores/catalog.js";
import { useToastStore } from "../src/stores/toast.js";

beforeEach(async () => {
  await allure.epic("Review & Rules");
  await allure.feature("Frontend");
  await allure.story("Review store");
});

function mockOnLine(value) {
  const ownBefore = Object.getOwnPropertyDescriptor(navigator, "onLine");
  Object.defineProperty(navigator, "onLine", { configurable: true, get: () => value });
  return () => {
    if (ownBefore) {
      Object.defineProperty(navigator, "onLine", ownBefore);
    } else {
      delete navigator.onLine;
    }
  };
}

beforeEach(() => {
  localStorage.clear();
  setActivePinia(createPinia());
  // Default: page-1 loads trigger loadStuckReceipts() -> getReceiptQueue().
  // Mock it here so tests that don't care about the stuck-receipts queue
  // never fall through to a real fetch(). Tests that do care override with
  // mockResolvedValueOnce/mockRejectedValueOnce/etc.
  vi.spyOn(receiptsApi, "getReceiptQueue").mockResolvedValue({ items: [], has_more: false });
  // Default: reloads never answer, so a test sees only what the store does by itself.
  vi.spyOn(reviewApi, "getReviewFeed").mockReturnValue(new Promise(() => {}));
  vi.spyOn(reviewApi, "getExpensesFeed").mockReturnValue(new Promise(() => {}));
});

afterEach(() => {
  vi.restoreAllMocks();
});

function seedCatalog() {
  const catalog = useCatalogStore();
  catalog.replaceSnapshot({
    catalog_version: 1,
    category_groups: [{ id: 1, name: "food", is_active: true }],
    categories: [{ id: 2, group_id: 1, name: "snacks", is_active: true }],
    events: [],
    tags: [],
  });
}

describe("review store: correct()", () => {
  it("calls approveRule with item.id (not expense_id)", async () => {
    const spy = vi
      .spyOn(reviewApi, "approveRule")
      .mockResolvedValueOnce({ updated_expenses_count: 1 });

    seedCatalog();
    const store = useReviewStore();
    store.items = [{ id: 7, expense_id: 42, is_doubtful: true, name: "hleb", count: 1 }];

    await store.correct(store.items[0], 2);

    expect(spy).toHaveBeenCalledWith(7, 2, undefined);
  });

  it("passes the rule tags to approveRule and reports that the rule was saved", async () => {
    const spy = vi.spyOn(reviewApi, "approveRule").mockResolvedValueOnce({ updated_expenses_count: 1 });
    seedCatalog();
    const store = useReviewStore();
    store.items = [{ id: 7, expense_id: null, is_doubtful: true, name: "hleb", count: 1 }];

    expect(await store.correct(store.items[0], 2, [5])).toBe(true);

    expect(spy).toHaveBeenCalledWith(7, 2, [5]);
    expect(store.items).toHaveLength(0);
  });

  it("shows one error, keeps the item and reports the failure when approval fails", async () => {
    vi.spyOn(reviewApi, "approveRule").mockRejectedValueOnce(new Error("Server error"));
    seedCatalog();
    const showSpy = vi.spyOn(useToastStore(), "show");
    const store = useReviewStore();
    store.items = [{ id: 7, expense_id: 42, is_doubtful: true, name: "hleb", count: 1 }];
    store.doubtfulCount = 1;

    expect(await store.correct(store.items[0], 2, [5])).toBe(false);

    expect(showSpy.mock.calls).toEqual([["Server error", "error"]]);
    expect(store.items).toHaveLength(1);
    expect(store.doubtfulCount).toBe(1);
  });

  it("confirms an expense correction without calling the rules API", async () => {
    const correctionSpy = vi
      .spyOn(expenseCorrections, "correctCategory")
      .mockResolvedValueOnce({ corrected_expense_id: 42, batch_updated_count: 0 });
    const ruleSpy = vi.spyOn(reviewApi, "approveRule");

    seedCatalog();
    const store = useReviewStore();
    store.items = [
      {
        id: 42,
        expense_id: 42,
        review_kind: "expense_correction",
        is_doubtful: true,
        count: 1,
      },
    ];
    store.expenses = [{ id: 42, category_id: 1, confidence_level: 1 }];
    store.doubtfulCount = 1;

    await store.correct(store.items[0], 2);

    expect(correctionSpy).toHaveBeenCalledWith(42, 2, "single");
    expect(ruleSpy).not.toHaveBeenCalled();
    expect(store.items).toHaveLength(0);
    expect(store.doubtfulCount).toBe(0);
    expect(reviewApi.getExpensesFeed).toHaveBeenCalledWith({ page: 1, pageSize: 20 });
  });

  it("does not remove a rule whose id matches a confirmed correction expense", async () => {
    vi.spyOn(expenseCorrections, "correctCategory").mockResolvedValueOnce({
      corrected_expense_id: 42,
      batch_updated_count: 0,
    });
    seedCatalog();
    const store = useReviewStore();
    store.items = [
      { id: 42, is_doubtful: true, name: "rule" },
      {
        id: 42,
        expense_id: 42,
        review_kind: "expense_correction",
        is_doubtful: true,
      },
    ];

    await store.correct(store.items[1], 2);

    expect(store.items).toEqual([{ id: 42, is_doubtful: true, name: "rule" }]);
  });

  it("reports a confirmed correction without claiming that a rule was saved", async () => {
    vi.spyOn(expenseCorrections, "correctCategory").mockResolvedValueOnce({
      count: 1,
      corrected_expense_id: 42,
      batch_updated_count: 0,
    });
    seedCatalog();
    const showSpy = vi.spyOn(useToastStore(), "show");
    const store = useReviewStore();
    store.items = [
      { id: 42, expense_id: 42, review_kind: "expense_correction", is_doubtful: true },
    ];

    await store.correct(store.items[0], 2);

    expect(showSpy).toHaveBeenCalledWith("Updated 1 expenses → snacks", "success");
  });

  it("removes corrected doubtful item from items leaving remaining doubtful items intact", async () => {
    vi.spyOn(reviewApi, "approveRule").mockResolvedValueOnce({ updated_expenses_count: 1 });

    seedCatalog();
    const store = useReviewStore();
    store.items = [
      { id: 7, expense_id: 42, is_doubtful: true, name: "hleb", count: 1 },
      { id: 8, expense_id: 99, is_doubtful: true, name: "mleko", count: 1 },
    ];

    await store.correct(store.items[0], 2);

    expect(store.items).toHaveLength(1);
    expect(store.items[0].id).toBe(8);
    expect(store.items[0].is_doubtful).toBe(true);
  });

  it("removes corrected doubtful item from items and decrements doubtfulCount", async () => {
    vi.spyOn(reviewApi, "approveRule").mockResolvedValueOnce({ updated_expenses_count: 1 });

    seedCatalog();
    const store = useReviewStore();
    store.items = [{ id: 7, expense_id: 42, is_doubtful: true, name: "hleb", count: 1 }];
    store.doubtfulCount = 1;

    await store.correct(store.items[0], 2);

    expect(store.items).toHaveLength(0);
    expect(store.doubtfulCount).toBe(0);
  });

  it("uses updated_expenses_count from result for toast count", async () => {
    vi.spyOn(reviewApi, "approveRule").mockResolvedValueOnce({ updated_expenses_count: 5 });
    seedCatalog();
    const toast = useToastStore();
    const showSpy = vi.spyOn(toast, "show");
    const store = useReviewStore();
    store.items = [{ id: 7, expense_id: 42, is_doubtful: true, name: "hleb", count: 1 }];

    await store.correct(store.items[0], 2);

    expect(showSpy).toHaveBeenCalledWith(expect.stringContaining("5"), "success");
  });
});

describe("review store: markDirty()", () => {
  it("sets dirtyFlag to true and persists to localStorage", () => {
    const store = useReviewStore();
    expect(store.dirtyFlag).toBe(false);
    store.markDirty();
    expect(store.dirtyFlag).toBe(true);
    expect(localStorage.getItem("dinary:review:dirty")).toBe("1");
  });
});

describe("review store: loadIfNeeded()", () => {
  it("fetches (reset + page 1) when dirtyFlag is set", async () => {
    vi.spyOn(reviewApi, "getReviewFeed").mockResolvedValue({
      items: [{ id: 1, is_doubtful: false }],
      doubtful_count: 0,
      has_more: false,
      receipts_queue: { pending: 0, in_progress: 0, sleeping: 0, poisoned: 0 },
    });
    const store = useReviewStore();
    store.markDirty();
    await store.loadIfNeeded();
    expect(reviewApi.getReviewFeed).toHaveBeenCalledTimes(1);
    expect(store.items).toHaveLength(1);
  });

  it("fetches when no lastFetchedAt (never loaded)", async () => {
    vi.spyOn(reviewApi, "getReviewFeed").mockResolvedValue({
      items: [],
      doubtful_count: 0,
      has_more: false,
      receipts_queue: { pending: 0, in_progress: 0, sleeping: 0, poisoned: 0 },
    });
    const store = useReviewStore();
    expect(store.lastFetchedAt).toBeNull();
    await store.loadIfNeeded();
    expect(reviewApi.getReviewFeed).toHaveBeenCalledTimes(1);
  });

  it("fetches when data is older than 24h", async () => {
    const old = Date.now() - 25 * 60 * 60 * 1000;
    localStorage.setItem("dinary:review:fetchedAt", String(old));
    vi.spyOn(reviewApi, "getReviewFeed").mockResolvedValue({
      items: [],
      doubtful_count: 0,
      has_more: false,
      receipts_queue: { pending: 0, in_progress: 0, sleeping: 0, poisoned: 0 },
    });
    setActivePinia(createPinia());
    const store = useReviewStore();
    await store.loadIfNeeded();
    expect(reviewApi.getReviewFeed).toHaveBeenCalledTimes(1);
  });

  it("skips fetch when clean and data is recent", async () => {
    localStorage.setItem("dinary:review:fetchedAt", String(Date.now() - 60_000));
    localStorage.setItem(
      "dinary:review:v1",
      JSON.stringify({
        items: [{ id: 1, category_name: "food" }],
        doubtfulCount: 0,
        receiptsQueue: { pending: 0, in_progress: 0, sleeping: 0, poisoned: 0 },
        hasMore: false,
        page: 1,
      }),
    );
    vi.spyOn(reviewApi, "getReviewFeed").mockResolvedValue({
      items: [],
      doubtful_count: 0,
      has_more: false,
      receipts_queue: { pending: 0, in_progress: 0, sleeping: 0, poisoned: 0 },
    });
    setActivePinia(createPinia());
    const store = useReviewStore();
    expect(store.dirtyFlag).toBe(false);
    await store.loadIfNeeded();
    expect(reviewApi.getReviewFeed).not.toHaveBeenCalled();
  });
});

describe("review store: receipts_queue clears dirty flag", () => {
  it("clears dirtyFlag when loadNextPage returns empty queue and doubtful_count=0", async () => {
    vi.spyOn(reviewApi, "getReviewFeed").mockResolvedValue({
      items: [],
      doubtful_count: 0,
      has_more: false,
      receipts_queue: { pending: 0, in_progress: 0, sleeping: 0, poisoned: 0 },
    });
    const store = useReviewStore();
    store.markDirty();
    await store.loadNextPage();
    expect(store.dirtyFlag).toBe(false);
    expect(localStorage.getItem("dinary:review:dirty")).toBeNull();
  });

  it("re-marks dirtyFlag when queue is non-empty after load (pending)", async () => {
    vi.spyOn(reviewApi, "getReviewFeed").mockResolvedValue({
      items: [],
      doubtful_count: 0,
      has_more: false,
      receipts_queue: { pending: 2, in_progress: 0, sleeping: 0, poisoned: 0 },
    });
    const store = useReviewStore();
    await store.loadNextPage();
    expect(store.dirtyFlag).toBe(true);
    expect(localStorage.getItem("dinary:review:dirty")).toBe("1");
  });

  it("re-marks dirtyFlag when queue has in_progress items", async () => {
    vi.spyOn(reviewApi, "getReviewFeed").mockResolvedValue({
      items: [],
      doubtful_count: 0,
      has_more: false,
      receipts_queue: { pending: 0, in_progress: 1, sleeping: 0, poisoned: 0 },
    });
    const store = useReviewStore();
    await store.loadNextPage();
    expect(store.dirtyFlag).toBe(true);
  });

  it("re-marks dirtyFlag when queue has sleeping or poisoned items", async () => {
    vi.spyOn(reviewApi, "getReviewFeed").mockResolvedValue({
      items: [],
      doubtful_count: 0,
      has_more: false,
      receipts_queue: { pending: 0, in_progress: 0, sleeping: 1, poisoned: 1 },
    });
    const store = useReviewStore();
    await store.loadNextPage();
    expect(store.dirtyFlag).toBe(true);
  });

  it("marks llm store dirty when receipt queue is non-empty", async () => {
    vi.spyOn(reviewApi, "getReviewFeed").mockResolvedValue({
      items: [],
      doubtful_count: 0,
      has_more: false,
      receipts_queue: { pending: 1, in_progress: 0, sleeping: 0, poisoned: 0 },
    });
    vi.spyOn(llmApi, "getStatus").mockResolvedValue({ providers: [], health: null });
    const store = useReviewStore();
    const llm = useLlmStore();
    await store.loadNextPage();
    expect(llm.dirtyFlag).toBe(true);
    expect(localStorage.getItem("dinary:llm:dirty")).toBe("1");
  });

  it("does not mark llm store dirty when receipt queue is empty", async () => {
    vi.spyOn(reviewApi, "getReviewFeed").mockResolvedValue({
      items: [],
      doubtful_count: 0,
      has_more: false,
      receipts_queue: { pending: 0, in_progress: 0, sleeping: 0, poisoned: 0 },
    });
    vi.spyOn(llmApi, "getStatus").mockResolvedValue({ providers: [], health: null });
    const store = useReviewStore();
    const llm = useLlmStore();
    await store.loadNextPage();
    expect(llm.dirtyFlag).toBe(false);
  });

  it("clears dirtyFlag even when doubtful_count > 0", async () => {
    vi.spyOn(reviewApi, "getReviewFeed").mockResolvedValue({
      items: [],
      doubtful_count: 3,
      has_more: false,
      receipts_queue: { pending: 0, in_progress: 0, sleeping: 0, poisoned: 0 },
    });
    const store = useReviewStore();
    store.markDirty();
    await store.loadNextPage();
    expect(store.dirtyFlag).toBe(false);
    expect(localStorage.getItem("dinary:review:dirty")).toBeNull();
  });

  it("populates receiptsQueue from feed response", async () => {
    vi.spyOn(reviewApi, "getReviewFeed").mockResolvedValue({
      items: [],
      doubtful_count: 0,
      has_more: false,
      receipts_queue: { pending: 1, in_progress: 2, sleeping: 3, poisoned: 0 },
    });
    const store = useReviewStore();
    await store.loadNextPage();
    expect(store.receiptsQueue.pending).toBe(1);
    expect(store.receiptsQueue.in_progress).toBe(2);
    expect(store.receiptsQueue.sleeping).toBe(3);
    expect(store.receiptsQueue.poisoned).toBe(0);
  });

  it("sets lastFetchedAt after successful loadNextPage", async () => {
    vi.spyOn(reviewApi, "getReviewFeed").mockResolvedValue({
      items: [],
      doubtful_count: 0,
      has_more: false,
      receipts_queue: { pending: 0, in_progress: 0, sleeping: 0, poisoned: 0 },
    });
    const store = useReviewStore();
    const before = Date.now();
    await store.loadNextPage();
    expect(store.lastFetchedAt).toBeGreaterThanOrEqual(before);
  });

  it("reset() clears lastFetchedAt from localStorage", () => {
    localStorage.setItem("dinary:review:fetchedAt", String(Date.now()));
    const store = useReviewStore();
    store.reset();
    expect(store.lastFetchedAt).toBeNull();
    expect(localStorage.getItem("dinary:review:fetchedAt")).toBeNull();
  });
});

describe("review store: loadNextPage() offline", () => {
  it("suppresses error toast when offline and API fails", async () => {
    vi.spyOn(reviewApi, "getReviewFeed").mockRejectedValueOnce(new Error("Network error"));
    const restore = mockOnLine(false);
    try {
      const store = useReviewStore();
      const { useToastStore } = await import("../src/stores/toast.js");
      const toast = useToastStore();
      const showSpy = vi.spyOn(toast, "show");
      await store.loadNextPage();
      expect(showSpy).not.toHaveBeenCalled();
    } finally {
      restore();
    }
  });

  it("shows error toast when online and API fails", async () => {
    vi.spyOn(reviewApi, "getReviewFeed").mockRejectedValueOnce(new Error("Server error"));
    const store = useReviewStore();
    const { useToastStore } = await import("../src/stores/toast.js");
    const toast = useToastStore();
    const showSpy = vi.spyOn(toast, "show");
    await store.loadNextPage();
    expect(showSpy).toHaveBeenCalledWith(expect.stringContaining("Server error"), "error");
  });
});

describe("review store: loadNextPage()", () => {
  it("appends items and tracks hasMore", async () => {
    vi.spyOn(reviewApi, "getReviewFeed").mockResolvedValueOnce({
      items: [{ id: 1, is_doubtful: false }],
      doubtful_count: 0,
      has_more: false,
    });

    const store = useReviewStore();
    await store.loadNextPage();

    expect(store.items).toHaveLength(1);
    expect(store.hasMore).toBe(false);
  });

  it("deduplicates incoming items by id to prevent double-display after local correction", async () => {
    vi.spyOn(reviewApi, "getReviewFeed").mockResolvedValueOnce({
      items: [{ id: 42, is_doubtful: false, name: "hleb" }],
      doubtful_count: 0,
      has_more: false,
    });

    const store = useReviewStore();
    // Simulate a locally-converted certain item already in the list (same id=42)
    store.items = [{ id: 42, is_doubtful: false, name: "hleb" }];

    await store.loadNextPage();

    expect(store.items).toHaveLength(1);
  });

  it("keeps a rule and correction expense that share the same numeric id", async () => {
    vi.spyOn(reviewApi, "getReviewFeed").mockResolvedValueOnce({
      items: [
        { id: 42, is_doubtful: true, name: "rule" },
        { id: 42, review_kind: "expense_correction", is_doubtful: true },
      ],
      doubtful_count: 2,
      has_more: false,
    });

    const store = useReviewStore();
    await store.loadNextPage();

    expect(store.items).toHaveLength(2);
  });
});

describe("review store: updateExpense()", () => {
  it("calls editExpense API with the given payload", async () => {
    const spy = vi.spyOn(expenseCorrections, "editExpense").mockResolvedValueOnce({
      id: 10,
      category_id: 20,
      category_name: "cafe",
      tag_ids: [5],
      event_id: 3,
      event_name: "Trip",
    });

    const store = useReviewStore();
    await store.updateExpense(10, { category_id: 20, tag_ids: [5], event_id: 3 });

    expect(spy).toHaveBeenCalledWith(10, { category_id: 20, tag_ids: [5], event_id: 3 });
  });

  it("shows error toast and rethrows when API fails", async () => {
    vi.spyOn(expenseCorrections, "editExpense").mockRejectedValueOnce(new Error("Server error"));
    const store = useReviewStore();
    const toast = useToastStore();
    const showSpy = vi.spyOn(toast, "show");
    await expect(store.updateExpense(10, {})).rejects.toThrow("Server error");
    expect(showSpy).toHaveBeenCalledWith(expect.stringContaining("Server error"), "error");
  });

  it("keeps a rule without an expense ID whose own ID equals the edited expense", async () => {
    vi.spyOn(expenseCorrections, "editExpense").mockResolvedValueOnce({});
    const store = useReviewStore();
    store.items = [{ id: 42, expense_id: null, is_doubtful: true, name: "hleb" }];
    store.doubtfulCount = 1;

    await store.updateExpense(42, { update_rule: true });

    expect(store.items).toHaveLength(1);
    expect(store.doubtfulCount).toBe(1);
  });

  it("does not modify items when update_rule is false", async () => {
    vi.spyOn(expenseCorrections, "editExpense").mockResolvedValueOnce({});
    const store = useReviewStore();
    store.items = [{ id: 7, expense_id: 42, is_doubtful: true, name: "hleb" }];
    store.doubtfulCount = 1;

    await store.updateExpense(42, { update_rule: false });

    expect(store.items).toHaveLength(1);
    expect(store.doubtfulCount).toBe(1);
  });

  it("does not remove certain items (is_doubtful: false) even when update_rule is true", async () => {
    vi.spyOn(expenseCorrections, "editExpense").mockResolvedValueOnce({});
    const store = useReviewStore();
    store.items = [{ id: 7, expense_id: 42, is_doubtful: false, name: "hleb" }];
    store.doubtfulCount = 0;

    await store.updateExpense(42, { update_rule: true });

    expect(store.items).toHaveLength(1);
    expect(store.doubtfulCount).toBe(0);
  });
});

describe("review store: updateExpense() list patch", () => {
  beforeEach(() => {
    vi.spyOn(expenseCorrections, "editExpense").mockResolvedValue(null);
  });

  const ROWS = [
    { id: 3, comment: "c", tags: [], receipt_id: null, datetime: "2026-05-10 10:00:00+02:00" },
    { id: 2, comment: "b", tags: [], receipt_id: null, datetime: "2026-05-08 10:00:00+02:00" },
    { id: 1, comment: "a", tags: [], receipt_id: null, datetime: "2026-05-05 10:00:00+02:00" },
  ];
  const UNTOUCHED = { category_id: 2, category_selected: false };

  function loadedStore(hasMore) {
    const store = useReviewStore();
    store.expenses = ROWS;
    store.expensesPage = 1;
    store.expensesHasMore = hasMore;
    return store;
  }

  it("patches only the edited row, keeps it in the cache and loads nothing", async () => {
    const store = loadedStore(true);

    await store.updateExpense(2, UNTOUCHED, { comment: "new", tags: [{ id: 3 }] });

    expect(store.expenses).toEqual([ROWS[0], { ...ROWS[1], comment: "new", tags: [{ id: 3 }] }, ROWS[2]]);
    expect(JSON.parse(localStorage.getItem("dinary:review:expenses:v1")).items[1].comment).toBe("new");
    expect(reviewApi.getExpensesFeed).not.toHaveBeenCalled();
    expect(reviewApi.getReviewFeed).not.toHaveBeenCalled();
  });

  it("ignores an expense that is not loaded", async () => {
    const store = loadedStore(false);
    await store.updateExpense(99, UNTOUCHED, { comment: "new" });
    expect(store.expenses).toEqual(ROWS);
  });

  it("leaves the row alone when the edit fails", async () => {
    expenseCorrections.editExpense.mockRejectedValueOnce(new Error("boom"));
    const store = loadedStore(false);
    await expect(store.updateExpense(2, UNTOUCHED, { comment: "new" })).rejects.toThrow("boom");
    expect(store.expenses).toEqual(ROWS);
  });

  it("re-sorts the loaded list newest first after a date change", async () => {
    const store = loadedStore(true);
    await store.updateExpense(3, UNTOUCHED, { datetime: "2026-05-06 10:00:00+02:00" });
    expect(store.expenses.map((e) => e.id)).toEqual([2, 3, 1]);
    expect(reviewApi.getExpensesFeed).not.toHaveBeenCalled();
  });

  it("reloads the feed when the expense moves past the loaded pages and more exist", async () => {
    reviewApi.getExpensesFeed.mockResolvedValue({ items: [ROWS[1]], has_more: true });
    const store = loadedStore(true);
    await store.updateExpense(3, UNTOUCHED, { datetime: "2026-04-01 10:00:00+02:00" });
    await flushPromises();
    expect(reviewApi.getExpensesFeed.mock.calls).toEqual([[{ page: 1, pageSize: 20 }]]);
    expect(store.expenses).toEqual([ROWS[1]]);
  });

  it("reloads when a page was loading during the edit, because it may hold the old row", async () => {
    let answerOld;
    reviewApi.getExpensesFeed.mockReturnValueOnce(new Promise((r) => { answerOld = r; }));
    reviewApi.getExpensesFeed.mockResolvedValueOnce({ items: [{ ...ROWS[0], comment: "new" }], has_more: false });
    const store = useReviewStore();
    store.expenses = ROWS;
    const load = store.loadExpensesNextPage();

    await store.updateExpense(3, UNTOUCHED, { comment: "new" });
    answerOld({ items: ROWS, has_more: false });
    await load;
    await flushPromises();

    expect(reviewApi.getExpensesFeed).toHaveBeenCalledTimes(2);
    expect(store.expenses.map((e) => e.comment)).toEqual(["new"]);
  });
});

describe("review store: reload after a category or rule change", () => {
  const EMPTY_QUEUE = { pending: 0, in_progress: 0, sleeping: 0, poisoned: 0 };

  function feed(rows, more = false) {
    return { items: rows, doubtful_count: rows.length, has_more: more, receipts_queue: EMPTY_QUEUE };
  }

  function loadedStore() {
    seedCatalog();
    const store = useReviewStore();
    store.items = [{ id: 7, expense_id: 42, is_doubtful: true, name: "hleb" }];
    store.doubtfulCount = 1;
    store.page = 1;
    store.hasMore = false;
    store.expenses = [
      { id: 42, rule_id: 7, receipt_id: 1, confidence_level: 2, category_id: 1 },
      { id: 43, rule_id: 7, receipt_id: 2, confidence_level: 2, category_id: 1 },
    ];
    store.expensesPage = 1;
    store.expensesHasMore = false;
    return store;
  }

  const SERVER_ROWS = [
    { id: 42, rule_id: 7, receipt_id: 1, confidence_level: 4, category_id: 2 },
    { id: 43, rule_id: 7, receipt_id: 2, confidence_level: 4, category_id: 2 },
  ];

  it.each([
    ["approving the rule", (store) => store.correct(store.items[0], 2)],
    ["editing one expense with its rule", (store) =>
      store.updateExpense(42, { category_id: 2, category_selected: false, update_rule: true })],
    ["choosing a category", (store) => store.updateExpense(42, { category_id: 2, scope: "month" })],
  ])("shows the linked expense as the server has it after %s", async (_name, act) => {
    vi.spyOn(reviewApi, "approveRule").mockResolvedValue({ updated_expenses_count: 2 });
    vi.spyOn(expenseCorrections, "editExpense").mockResolvedValue(null);
    const store = loadedStore();
    reviewApi.getReviewFeed.mockResolvedValue(feed([]));
    reviewApi.getExpensesFeed.mockResolvedValue({ items: SERVER_ROWS, has_more: false });

    await act(store);
    await flushPromises();

    expect(store.expenses).toEqual(SERVER_ROWS);
    expect(store.items).toEqual([]);
    expect(store.doubtfulCount).toBe(0);
  });

  it("reloads both lists when a save confirms a correction whose category was not touched", async () => {
    vi.spyOn(expenseCorrections, "editExpense").mockResolvedValue(null);
    const store = loadedStore();
    store.expenses = [{ id: 42, rule_id: null, receipt_id: 1, confidence_level: 1, category_id: 1 }];

    await store.updateExpense(42, { category_id: 1, category_selected: false }, { comment: "x" });

    expect(reviewApi.getReviewFeed).toHaveBeenCalledTimes(1);
    expect(reviewApi.getExpensesFeed).toHaveBeenCalledTimes(1);
  });

  it("loads no list when a comment of a classified receipt item is edited", async () => {
    vi.spyOn(expenseCorrections, "editExpense").mockResolvedValue(null);
    const store = loadedStore();

    await store.updateExpense(42, { category_id: 1, category_selected: false }, { comment: "x" });

    expect(reviewApi.getReviewFeed).not.toHaveBeenCalled();
    expect(reviewApi.getExpensesFeed).not.toHaveBeenCalled();
  });

  it("drops the answer of the first reload when a second edit follows", async () => {
    vi.spyOn(expenseCorrections, "editExpense").mockResolvedValue(null);
    const store = loadedStore();
    const answers = [];
    reviewApi.getExpensesFeed.mockImplementation(() => new Promise((r) => answers.push(r)));

    await store.updateExpense(42, { category_id: 2 });
    await store.updateExpense(43, { category_id: 2 });
    answers[1]({ items: SERVER_ROWS, has_more: false });
    await flushPromises();
    answers[0]({ items: [SERVER_ROWS[0], store.expenses[1], { id: 9 }], has_more: true });
    await flushPromises();

    expect(store.expenses).toEqual(SERVER_ROWS);
    expect(store.expensesHasMore).toBe(false);
  });

  it.each(["getReviewFeed", "getExpensesFeed"])(
    "keeps the edit saved and the lists stale when %s fails",
    async (failing) => {
      vi.spyOn(reviewApi, "approveRule").mockResolvedValue({ updated_expenses_count: 2 });
      const store = loadedStore();
      const shown = vi.spyOn(useToastStore(), "show");
      reviewApi.getReviewFeed.mockResolvedValue(feed([]));
      reviewApi.getExpensesFeed.mockResolvedValue({ items: SERVER_ROWS, has_more: false });
      reviewApi[failing].mockRejectedValueOnce(new Error("offline"));

      expect(await store.correct(store.items[0], 2)).toBe(true);
      await flushPromises();

      expect(shown.mock.calls.map(([, tone]) => tone)).toEqual(["success", "info"]);
      expect(shown.mock.calls[1][0]).toContain("saved");
      expect(store.dirtyFlag).toBe(true);
      expect(localStorage.getItem("dinary:review:dirty")).toBe("1");

      await Promise.all([store.loadIfNeeded(), store.loadExpensesIfNeeded()]);
      expect(store.expenses).toEqual(SERVER_ROWS);
      expect(store.dirtyFlag).toBe(false);
    },
  );

  it("keeps the rows after a failed reload and replaces them from page one on the next load", async () => {
    vi.spyOn(expenseCorrections, "editExpense").mockResolvedValue(null);
    const store = loadedStore();
    reviewApi.getExpensesFeed.mockRejectedValueOnce(new Error("offline"));

    await store.updateExpense(42, { category_id: 2 });
    await flushPromises();
    expect(store.expenses.map((e) => e.id)).toEqual([42, 43]);
    expect(store.expensesLoading).toBe(false);

    reviewApi.getExpensesFeed.mockResolvedValueOnce({ items: [SERVER_ROWS[1]], has_more: false });
    await store.loadExpensesNextPage();
    expect(reviewApi.getExpensesFeed).toHaveBeenLastCalledWith({ page: 1, pageSize: 20 });
    expect(store.expenses).toEqual([SERVER_ROWS[1]]);
  });

  it("loads again after a restart that interrupted a reload", async () => {
    vi.spyOn(reviewApi, "approveRule").mockResolvedValue({ updated_expenses_count: 1 });
    localStorage.setItem("dinary:review:fetchedAt", String(Date.now()));
    const store = loadedStore();
    store.items = [...store.items, { id: 8, is_doubtful: true }];
    await store.correct(store.items[0], 2);

    setActivePinia(createPinia());
    reviewApi.getReviewFeed.mockResolvedValue(feed([{ id: 9 }]));
    reviewApi.getExpensesFeed.mockResolvedValue({ items: SERVER_ROWS, has_more: false });
    const restarted = useReviewStore();
    expect(restarted.items.map((i) => i.id)).toEqual([8]);
    await Promise.all([restarted.loadIfNeeded(), restarted.loadExpensesIfNeeded()]);

    expect(restarted.items.map((i) => i.id)).toEqual([9]);
    expect(restarted.expenses).toEqual(SERVER_ROWS);
  });
});

describe("review store: answers that arrive after a reset", () => {
  const feed = (id, more) => ({ items: [{ id }], doubtful_count: id, has_more: more });

  function deferredFeed() {
    const calls = [];
    reviewApi.getReviewFeed.mockImplementation(
      () => new Promise((resolve, reject) => calls.push({ resolve, reject })),
    );
    return calls;
  }

  it.each([["old first", [0, 1]], ["new first", [1, 0]]])(
    "keeps only the new review rows with the %s",
    async (_name, order) => {
      const calls = deferredFeed();
      const store = useReviewStore();
      const old = store.loadNextPage();
      store.reset();
      const fresh = store.loadNextPage();
      for (const i of order) {
        calls[i].resolve(i === 0 ? feed(50, true) : feed(1, false));
        await flushPromises();
      }
      await Promise.all([old, fresh]);

      expect(store.items).toEqual([{ id: 1 }]);
      expect(store.doubtfulCount).toBe(1);
      expect(store.page).toBe(1);
      expect(store.hasMore).toBe(false);
    },
  );

  it("ignores an old failure while the new page is still loading", async () => {
    const calls = deferredFeed();
    const shown = vi.spyOn(useToastStore(), "show");
    const store = useReviewStore();
    const old = store.loadNextPage();
    store.reset();
    const fresh = store.loadNextPage();
    calls[0].reject(new Error("late"));
    await old;

    expect(shown).not.toHaveBeenCalled();
    expect(store.loading).toBe(true);
    await store.loadNextPage();
    expect(calls).toHaveLength(2);

    calls[1].resolve(feed(1, false));
    await fresh;
    expect(store.items).toEqual([{ id: 1 }]);
  });
});

describe("review store: removing a row from a partly loaded list", () => {
  function pagedServer(api, rows) {
    reviewApi[api].mockImplementation(async ({ page, pageSize }) => ({
      items: rows.slice((page - 1) * pageSize, page * pageSize),
      doubtful_count: rows.length,
      has_more: page * pageSize < rows.length,
    }));
  }

  const numbered = () => Array.from({ length: 21 }, (_, i) => ({ id: i + 1 }));

  it("shows every remaining rule after one of 21 is approved", async () => {
    const rows = numbered();
    pagedServer("getReviewFeed", rows);
    vi.spyOn(reviewApi, "approveRule").mockImplementation(async (id) => {
      rows.splice(rows.findIndex((r) => r.id === id), 1);
      return { updated_expenses_count: 1 };
    });
    seedCatalog();
    const store = useReviewStore();
    await store.loadNextPage();

    await store.correct(store.items[0], 2);
    await flushPromises();
    await store.loadNextPage();

    expect(store.items.map((r) => r.id)).toEqual(rows.map((r) => r.id));
    expect(store.hasMore).toBe(false);
  });

  it("shows every remaining expense after one of 21 is deleted", async () => {
    const rows = numbered();
    pagedServer("getExpensesFeed", rows);
    vi.spyOn(expensesApi, "deleteExpense").mockImplementation(async () => { rows.shift(); });
    const store = useReviewStore();
    await store.loadExpensesNextPage();

    await store.deleteExpense(1);
    await flushPromises();
    await store.loadExpensesNextPage();

    expect(store.expenses.map((r) => r.id)).toEqual(rows.map((r) => r.id));
  });

  it("reloads when the next page was read after the delete but arrived before its answer", async () => {
    const rows = numbered();
    pagedServer("getExpensesFeed", rows);
    let finishDelete;
    vi.spyOn(expensesApi, "deleteExpense").mockImplementation(() => {
      rows.shift();
      return new Promise((r) => { finishDelete = r; });
    });
    const store = useReviewStore();
    await store.loadExpensesNextPage();

    const deletion = store.deleteExpense(1);
    await store.loadExpensesNextPage();
    finishDelete();
    await deletion;
    await flushPromises();

    expect(store.expenses.map((r) => r.id)).toEqual(rows.map((r) => r.id));
  });

  it("drops a page that was loading when the row was removed", async () => {
    const rows = numbered();
    pagedServer("getExpensesFeed", rows);
    vi.spyOn(expensesApi, "deleteExpense").mockImplementation(async () => { rows.shift(); });
    const store = useReviewStore();
    await store.loadExpensesNextPage();
    let answerOld;
    reviewApi.getExpensesFeed.mockReturnValueOnce(new Promise((r) => { answerOld = r; }));
    const old = store.loadExpensesNextPage();

    await store.deleteExpense(1);
    await flushPromises();
    answerOld({ items: [], has_more: false });
    await old;

    expect(store.expenses).toHaveLength(20);
    expect(store.expensesPage).toBe(1);
  });

  it("loads nothing after a deletion from a fully loaded list", async () => {
    vi.spyOn(expensesApi, "deleteExpense").mockResolvedValue(null);
    const store = useReviewStore();
    store.expenses = [{ id: 1 }, { id: 2 }];
    store.expensesPage = 1;
    store.expensesHasMore = false;
    await store.deleteExpense(1);
    expect(store.expenses).toEqual([{ id: 2 }]);
    expect(reviewApi.getExpensesFeed).not.toHaveBeenCalled();
  });
});

describe("review store: loadExpensesNextPage() across a reset", () => {
  it("drops a page that was in flight when the list was reset", async () => {
    const store = useReviewStore();
    store.expenses = [{ id: 9, datetime: "2026-05-10 10:00:00+02:00" }];
    store.expensesPage = 1;
    store.expensesHasMore = true;
    let resolveStale;
    const fetchSpy = vi
      .spyOn(reviewApi, "getExpensesFeed")
      .mockImplementationOnce(() => new Promise((r) => { resolveStale = r; }))
      .mockResolvedValueOnce({ items: [{ id: 1, datetime: "2026-05-01 10:00:00+02:00" }], has_more: true });

    const stale = store.loadExpensesNextPage();
    store.resetExpenses();
    await store.loadExpensesNextPage();
    resolveStale({ items: [{ id: 50, datetime: "2026-01-01 10:00:00+02:00" }], has_more: false });
    await stale;

    expect(fetchSpy).toHaveBeenNthCalledWith(1, { page: 2, pageSize: 20 });
    expect(fetchSpy).toHaveBeenNthCalledWith(2, { page: 1, pageSize: 20 });
    expect(store.expenses.map((e) => e.id)).toEqual([1]);
    expect(store.expensesPage).toBe(1);
    expect(store.expensesHasMore).toBe(true);
    expect(store.expensesLoading).toBe(false);
  });
});

describe("review store: confirmAll()", () => {
  beforeEach(() => {
    vi.spyOn(reviewApi, "getExpensesFeed").mockResolvedValue({ items: [], has_more: false });
  });

  it("removes confirmed items from items list", async () => {
    vi.spyOn(reviewApi, "confirmAllRules").mockResolvedValueOnce({ confirmed: 2 });
    const store = useReviewStore();
    store.items = [
      { id: 1, is_doubtful: true },
      { id: 2, is_doubtful: true },
      { id: 3, is_doubtful: false },
    ];
    store.doubtfulCount = 2;
    await store.confirmAll([1, 2]);
    expect(store.items.map((i) => i.id)).toEqual([3]);
  });

  it("decrements doubtfulCount by confirmed count", async () => {
    vi.spyOn(reviewApi, "confirmAllRules").mockResolvedValueOnce({ confirmed: 2 });
    const store = useReviewStore();
    store.items = [
      { id: 1, is_doubtful: true },
      { id: 2, is_doubtful: true },
    ];
    store.doubtfulCount = 3;
    await store.confirmAll([1, 2]);
    expect(store.doubtfulCount).toBe(1);
  });

  it("never removes a correction expense with the same id as a confirmed rule", async () => {
    vi.spyOn(reviewApi, "confirmAllRules").mockResolvedValueOnce({ confirmed: 1 });
    const store = useReviewStore();
    store.items = [
      { id: 1, is_doubtful: true },
      { id: 1, review_kind: "expense_correction", is_doubtful: true },
    ];
    store.doubtfulCount = 2;

    await store.confirmAll([1]);

    expect(store.items).toEqual([
      { id: 1, review_kind: "expense_correction", is_doubtful: true },
    ]);
    expect(store.doubtfulCount).toBe(1);
  });

  it("shows success toast with count", async () => {
    vi.spyOn(reviewApi, "confirmAllRules").mockResolvedValueOnce({ confirmed: 3 });
    const store = useReviewStore();
    store.items = [{ id: 1, is_doubtful: true }, { id: 2, is_doubtful: true }, { id: 3, is_doubtful: true }];
    store.doubtfulCount = 3;
    const toast = useToastStore();
    const showSpy = vi.spyOn(toast, "show");
    await store.confirmAll([1, 2, 3]);
    expect(showSpy).toHaveBeenCalledWith(expect.stringContaining("3"), "success");
  });

  it("shows error toast when API fails", async () => {
    vi.spyOn(reviewApi, "confirmAllRules").mockRejectedValueOnce(new Error("Server error"));
    const store = useReviewStore();
    const toast = useToastStore();
    const showSpy = vi.spyOn(toast, "show");
    await store.confirmAll([1]);
    expect(showSpy).toHaveBeenCalledWith(expect.stringContaining("Server error"), "error");
  });

  it("reloads expenses after confirming so updated confidence_level is reflected", async () => {
    vi.spyOn(reviewApi, "confirmAllRules").mockResolvedValueOnce({ confirmed: 1 });
    vi.spyOn(reviewApi, "getExpensesFeed").mockResolvedValueOnce({
      items: [{ id: 10, confidence_level: 4, category_name: "food" }],
      has_more: false,
    });
    const store = useReviewStore();
    store.items = [{ id: 1, expense_id: 10, is_doubtful: true }];
    store.expenses = [{ id: 10, confidence_level: 2, category_name: "food" }];
    store.expensesPage = 1;

    await store.confirmAll([1]);
    await flushPromises();

    expect(reviewApi.getExpensesFeed).toHaveBeenCalled();
    expect(store.expenses[0].confidence_level).toBe(4);
  });
});

describe("review store: setOpenRow()", () => {
  it("sets openRowId to the given id", () => {
    const store = useReviewStore();
    expect(store.openRowId).toBeNull();
    store.setOpenRow(42);
    expect(store.openRowId).toBe(42);
  });

  it("updates openRowId when called again with a different id", () => {
    const store = useReviewStore();
    store.setOpenRow(1);
    store.setOpenRow(2);
    expect(store.openRowId).toBe(2);
  });
});

describe("review store: deleteExpense()", () => {
  it("calls deleteExpense API and removes the expense from the list", async () => {
    vi.spyOn(expensesApi, "deleteExpense").mockResolvedValueOnce(null);
    const store = useReviewStore();
    store.expenses = [
      { id: 10, category_name: "food", receipt_id: null },
      { id: 20, category_name: "transport", receipt_id: null },
    ];

    await store.deleteExpense(10);

    expect(expensesApi.deleteExpense).toHaveBeenCalledWith(10);
    expect(store.expenses.map((e) => e.id)).toEqual([20]);
  });

  it("marks the cache dirty after deleting an expense", async () => {
    vi.spyOn(expensesApi, "deleteExpense").mockResolvedValueOnce(null);
    const store = useReviewStore();
    store.expenses = [{ id: 5, receipt_id: null }];

    await store.deleteExpense(5);

    expect(store.dirtyFlag).toBe(true);
  });

  it("does not swallow API errors", async () => {
    vi.spyOn(expensesApi, "deleteExpense").mockRejectedValueOnce(new Error("Not found"));
    const store = useReviewStore();
    store.expenses = [{ id: 7, receipt_id: null }];

    await expect(store.deleteExpense(7)).rejects.toThrow("Not found");
    expect(store.expenses).toHaveLength(1);
  });
});

describe("review store: deleteReceipt()", () => {
  it("calls deleteReceipt API", async () => {
    vi.spyOn(receiptsApi, "deleteReceipt").mockResolvedValueOnce(null);
    vi.spyOn(reviewApi, "getReviewFeed").mockResolvedValueOnce({
      items: [],
      doubtful_count: 0,
      has_more: false,
      receipts_queue: { pending: 0, in_progress: 0, sleeping: 0, poisoned: 0 },
    });
    vi.spyOn(reviewApi, "getExpensesFeed").mockResolvedValueOnce({ items: [], has_more: false });
    const store = useReviewStore();
    store.expenses = [{ id: 1, receipt_id: 7 }];

    await store.deleteReceipt(7);

    expect(receiptsApi.deleteReceipt).toHaveBeenCalledWith(7);
  });

  it("reloads the rules feed after deleting a receipt", async () => {
    vi.spyOn(receiptsApi, "deleteReceipt").mockResolvedValueOnce(null);
    const feedSpy = vi.spyOn(reviewApi, "getReviewFeed").mockResolvedValueOnce({
      items: [{ id: 99, is_doubtful: true }],
      doubtful_count: 1,
      has_more: false,
      receipts_queue: { pending: 0, in_progress: 0, sleeping: 0, poisoned: 0 },
    });
    vi.spyOn(reviewApi, "getExpensesFeed").mockResolvedValueOnce({ items: [], has_more: false });
    const store = useReviewStore();

    await store.deleteReceipt(5);
    await flushPromises();

    expect(feedSpy).toHaveBeenCalledTimes(1);
    expect(store.items.map((i) => i.id)).toEqual([99]);
  });

  it("reloads the expenses feed after deleting a receipt", async () => {
    vi.spyOn(receiptsApi, "deleteReceipt").mockResolvedValueOnce(null);
    vi.spyOn(reviewApi, "getReviewFeed").mockResolvedValueOnce({
      items: [],
      doubtful_count: 0,
      has_more: false,
      receipts_queue: { pending: 0, in_progress: 0, sleeping: 0, poisoned: 0 },
    });
    const expSpy = vi.spyOn(reviewApi, "getExpensesFeed").mockResolvedValueOnce({
      items: [{ id: 10, receipt_id: 9 }],
      has_more: false,
    });
    const store = useReviewStore();

    await store.deleteReceipt(5);
    await flushPromises();

    expect(expSpy).toHaveBeenCalledTimes(1);
    expect(store.expenses.map((e) => e.id)).toEqual([10]);
  });

  it("does not swallow API errors", async () => {
    vi.spyOn(receiptsApi, "deleteReceipt").mockRejectedValueOnce(new Error("Not found"));
    const store = useReviewStore();
    store.expenses = [{ id: 1, receipt_id: 3 }];

    await expect(store.deleteReceipt(3)).rejects.toThrow("Not found");
    expect(store.expenses).toHaveLength(1);
  });
});

describe("review store: expenses localStorage cache", () => {
  it("initialises expenses from localStorage on store creation", () => {
    localStorage.setItem("dinary:review:expenses:v1", JSON.stringify({
      items: [{ id: 1, category_name: "food" }, { id: 2, category_name: "transport" }],
      page: 1,
      hasMore: false,
    }));
    setActivePinia(createPinia());
    const store = useReviewStore();
    expect(store.expenses).toHaveLength(2);
    expect(store.expensesPage).toBe(1);
    expect(store.expensesHasMore).toBe(false);
  });

  it("persists expenses to localStorage after loadExpensesNextPage succeeds", async () => {
    vi.spyOn(reviewApi, "getExpensesFeed").mockResolvedValueOnce({
      items: [{ id: 10, category_name: "food" }],
      has_more: false,
    });
    const store = useReviewStore();
    await store.loadExpensesNextPage();
    const cached = JSON.parse(localStorage.getItem("dinary:review:expenses:v1"));
    expect(cached.items).toHaveLength(1);
    expect(cached.items[0].id).toBe(10);
    expect(cached.page).toBe(1);
    expect(cached.hasMore).toBe(false);
  });

  it("loadExpensesIfNeeded skips fetch when not stale and cache is loaded (page > 0)", async () => {
    localStorage.setItem("dinary:review:fetchedAt", String(Date.now() - 60_000));
    localStorage.setItem(
      "dinary:review:v1",
      JSON.stringify({
        items: [{ id: 1, category_name: "food" }],
        doubtfulCount: 0,
        receiptsQueue: { pending: 0, in_progress: 0, sleeping: 0, poisoned: 0 },
        hasMore: false,
        page: 1,
      }),
    );
    localStorage.setItem("dinary:review:expenses:v1", JSON.stringify({
      items: [{ id: 5, category_name: "food" }],
      page: 1,
      hasMore: false,
    }));
    const feedSpy = vi.spyOn(reviewApi, "getExpensesFeed");
    setActivePinia(createPinia());
    const store = useReviewStore();
    await store.loadExpensesIfNeeded();
    expect(feedSpy).not.toHaveBeenCalled();
    expect(store.expenses).toHaveLength(1);
  });

  it("loadExpensesIfNeeded refetches when stale even if page > 0 from cache", async () => {
    localStorage.setItem("dinary:review:dirty", "1");
    localStorage.setItem("dinary:review:expenses:v1", JSON.stringify({
      items: [{ id: 5, category_name: "food" }],
      page: 1,
      hasMore: false,
    }));
    vi.spyOn(reviewApi, "getExpensesFeed").mockResolvedValueOnce({
      items: [{ id: 99, category_name: "new" }],
      has_more: false,
    });
    setActivePinia(createPinia());
    const store = useReviewStore();
    await store.loadExpensesIfNeeded();
    expect(reviewApi.getExpensesFeed).toHaveBeenCalledTimes(1);
    expect(store.expenses[0].id).toBe(99);
  });

  it("resetExpenses clears the localStorage cache", async () => {
    localStorage.setItem("dinary:review:expenses:v1", JSON.stringify({
      items: [{ id: 1 }], page: 1, hasMore: false,
    }));
    const store = useReviewStore();
    store.resetExpenses();
    expect(localStorage.getItem("dinary:review:expenses:v1")).toBeNull();
    expect(store.expenses).toHaveLength(0);
    expect(store.expensesPage).toBe(0);
  });

  it("reset() clears the expenses localStorage cache", () => {
    localStorage.setItem("dinary:review:expenses:v1", JSON.stringify({
      items: [{ id: 1 }], page: 1, hasMore: false,
    }));
    const store = useReviewStore();
    store.reset();
    expect(localStorage.getItem("dinary:review:expenses:v1")).toBeNull();
  });

  it("deleteExpense persists removal to localStorage", async () => {
    vi.spyOn(expensesApi, "deleteExpense").mockResolvedValueOnce(null);
    localStorage.setItem("dinary:review:expenses:v1", JSON.stringify({
      items: [{ id: 10 }, { id: 20 }], page: 1, hasMore: false,
    }));
    setActivePinia(createPinia());
    const store = useReviewStore();
    await store.deleteExpense(10);
    const cached = JSON.parse(localStorage.getItem("dinary:review:expenses:v1"));
    expect(cached.items.map((e) => e.id)).toEqual([20]);
  });
});

describe("review store: loadStuckReceipts()", () => {
  it("populates stuckReceipts from getReceiptQueue", async () => {
    vi.spyOn(receiptsApi, "getReceiptQueue").mockResolvedValueOnce({
      items: [{ receipt_id: 1, status: "poisoned", amount: 100, currency: "RSD" }],
      has_more: false,
    });
    const store = useReviewStore();

    await store.loadStuckReceipts();

    expect(store.stuckReceipts).toHaveLength(1);
    expect(store.stuckReceipts[0].receipt_id).toBe(1);
    expect(store.stuckReceiptsLoading).toBe(false);
  });

  it("does not run a second load while one is in flight", async () => {
    let resolveFirst;
    const spy = vi.spyOn(receiptsApi, "getReceiptQueue").mockReturnValueOnce(
      new Promise((resolve) => { resolveFirst = resolve; }),
    );
    const store = useReviewStore();

    const first = store.loadStuckReceipts();
    const second = store.loadStuckReceipts();
    resolveFirst({ items: [], has_more: false });
    await Promise.all([first, second]);

    expect(spy).toHaveBeenCalledTimes(1);
  });

  it("shows a toast on failure while online", async () => {
    vi.spyOn(receiptsApi, "getReceiptQueue").mockRejectedValueOnce(new Error("boom"));
    const restoreOnline = mockOnLine(true);
    const toast = useToastStore();
    const showSpy = vi.spyOn(toast, "show");
    const store = useReviewStore();

    await store.loadStuckReceipts();

    expect(showSpy).toHaveBeenCalledWith("boom", "error");
    expect(store.stuckReceiptsLoading).toBe(false);
    restoreOnline();
  });

  it("triggers automatically as part of loadNextPage when the queue is non-empty", async () => {
    vi.spyOn(reviewApi, "getReviewFeed").mockResolvedValueOnce({
      items: [],
      doubtful_count: 0,
      has_more: false,
      receipts_queue: { pending: 1, in_progress: 0, sleeping: 0, poisoned: 0 },
    });
    const queueSpy = vi.spyOn(receiptsApi, "getReceiptQueue").mockResolvedValueOnce({
      items: [{ receipt_id: 1, status: "pending", amount: 50, currency: "RSD" }],
      has_more: false,
    });
    const store = useReviewStore();

    await store.loadNextPage();

    expect(queueSpy).toHaveBeenCalledTimes(1);
    expect(store.stuckReceipts).toHaveLength(1);
  });

  it("refreshes (and clears) on the first page even when the queue is empty", async () => {
    vi.spyOn(receiptsApi, "getReceiptQueue").mockResolvedValueOnce({
      items: [{ receipt_id: 1, status: "poisoned", amount: 100, currency: "RSD" }],
      has_more: false,
    });
    const store = useReviewStore();
    await store.loadStuckReceipts();
    expect(store.stuckReceipts).toHaveLength(1);

    vi.spyOn(reviewApi, "getReviewFeed").mockResolvedValueOnce({
      items: [],
      doubtful_count: 0,
      has_more: false,
      receipts_queue: { pending: 0, in_progress: 0, sleeping: 0, poisoned: 0 },
    });
    const queueSpy = vi.spyOn(receiptsApi, "getReceiptQueue").mockResolvedValueOnce({
      items: [],
      has_more: false,
    });

    await store.loadNextPage();

    expect(queueSpy).toHaveBeenCalledTimes(1);
    expect(store.stuckReceipts).toHaveLength(0);
  });
});

describe("review store: resolveStuckReceipt()", () => {
  it("calls resolveReceipt and removes the item from stuckReceipts", async () => {
    vi.spyOn(receiptsApi, "resolveReceipt").mockResolvedValueOnce(null);
    vi.spyOn(reviewApi, "getReviewFeed").mockResolvedValue({
      items: [],
      doubtful_count: 0,
      has_more: false,
      receipts_queue: { pending: 0, in_progress: 0, sleeping: 0, poisoned: 0 },
    });
    vi.spyOn(reviewApi, "getExpensesFeed").mockResolvedValue({ items: [], has_more: false });
    vi.spyOn(receiptsApi, "getReceiptQueue").mockResolvedValue({
      items: [{ receipt_id: 2, status: "pending", amount: 50, currency: "RSD" }],
      has_more: false,
    });
    const store = useReviewStore();
    store.stuckReceipts = [
      { receipt_id: 1, status: "poisoned", amount: 100, currency: "RSD" },
      { receipt_id: 2, status: "pending", amount: 50, currency: "RSD" },
    ];

    await store.resolveStuckReceipt(1, { categoryId: 3 });

    expect(receiptsApi.resolveReceipt).toHaveBeenCalledWith(1, { categoryId: 3 });
    expect(store.stuckReceipts.map((i) => i.receipt_id)).toEqual([2]);
  });

  it("shows a success toast and refreshes the review feed and expenses", async () => {
    vi.spyOn(receiptsApi, "resolveReceipt").mockResolvedValueOnce(null);
    const feedSpy = vi.spyOn(reviewApi, "getReviewFeed").mockResolvedValue({
      items: [],
      doubtful_count: 0,
      has_more: false,
      receipts_queue: { pending: 0, in_progress: 0, sleeping: 0, poisoned: 0 },
    });
    const expensesSpy = vi.spyOn(reviewApi, "getExpensesFeed").mockResolvedValue({ items: [], has_more: false });
    vi.spyOn(receiptsApi, "getReceiptQueue").mockResolvedValue({ items: [], has_more: false });
    const toast = useToastStore();
    const showSpy = vi.spyOn(toast, "show");
    const store = useReviewStore();
    store.stuckReceipts = [{ receipt_id: 1, status: "poisoned", amount: 100, currency: "RSD" }];

    await store.resolveStuckReceipt(1, { categoryId: 3 });

    expect(feedSpy).toHaveBeenCalled();
    expect(expensesSpy).toHaveBeenCalled();
    expect(showSpy).toHaveBeenCalledWith("Expense created", "success");
  });

  it("propagates errors from resolveReceipt without removing the item", async () => {
    vi.spyOn(receiptsApi, "resolveReceipt").mockRejectedValueOnce(
      Object.assign(new Error("Receipt already resolved"), { status: 409 }),
    );
    const store = useReviewStore();
    store.stuckReceipts = [{ receipt_id: 1, status: "poisoned", amount: 100, currency: "RSD" }];

    await expect(store.resolveStuckReceipt(1, { categoryId: 3 })).rejects.toMatchObject({ status: 409 });
    expect(store.stuckReceipts).toHaveLength(1);
  });
});

describe("review store: analytics dirty flag", () => {
  const emptyQueue = { pending: 0, in_progress: 0, sleeping: 0, poisoned: 0 };

  function mockFeed(queue) {
    return vi.spyOn(reviewApi, "getReviewFeed").mockResolvedValue({
      items: [],
      doubtful_count: 0,
      has_more: false,
      receipts_queue: queue,
    });
  }

  it.each([
    ["pending", { ...emptyQueue, pending: 1 }],
    ["in_progress", { ...emptyQueue, in_progress: 1 }],
    ["sleeping", { ...emptyQueue, sleeping: 1 }],
  ])("marks analytics dirty while the receipt queue has %s jobs", async (_name, queue) => {
    mockFeed(queue);
    await useReviewStore().loadNextPage();
    expect(useAnalyticsStore().dirtyFlag).toBe(true);
    expect(localStorage.getItem("dinary:analytics:dirty")).toBe("1");
  });

  it("does not mark analytics dirty for poisoned-only or empty queues", async () => {
    mockFeed({ ...emptyQueue, poisoned: 2 });
    await useReviewStore().loadNextPage();
    expect(useAnalyticsStore().dirtyFlag).toBe(false);

    localStorage.clear();
    setActivePinia(createPinia());
    const spy = mockFeed(emptyQueue);
    spy.mockClear();
    await useReviewStore().loadNextPage();
    expect(spy).toHaveBeenCalledTimes(1);
    expect(useAnalyticsStore().dirtyFlag).toBe(false);
  });

  it("marks analytics dirty after correct()", async () => {
    vi.spyOn(reviewApi, "approveRule").mockResolvedValueOnce({ updated_expenses_count: 1 });
    seedCatalog();
    const store = useReviewStore();
    store.items = [{ id: 100, expense_id: 101, is_doubtful: true }];
    await store.correct(store.items[0], 2);
    expect(useAnalyticsStore().dirtyFlag).toBe(true);
  });

  it("marks analytics dirty after updateExpense()", async () => {
    vi.spyOn(expenseCorrections, "editExpense").mockResolvedValueOnce({ id: 10 });
    await useReviewStore().updateExpense(10, { category_id: 2 });
    expect(useAnalyticsStore().dirtyFlag).toBe(true);
  });

  it("does not mark analytics dirty when updateExpense() fails", async () => {
    vi.spyOn(expenseCorrections, "editExpense").mockRejectedValueOnce(new Error("boom"));
    await expect(useReviewStore().updateExpense(10, {})).rejects.toThrow("boom");
    expect(useAnalyticsStore().dirtyFlag).toBe(false);
  });

  it("marks analytics dirty after deleteExpense()", async () => {
    vi.spyOn(expensesApi, "deleteExpense").mockResolvedValueOnce(null);
    await useReviewStore().deleteExpense(5);
    expect(useAnalyticsStore().dirtyFlag).toBe(true);
  });

  it("marks analytics dirty after resolveStuckReceipt()", async () => {
    vi.spyOn(receiptsApi, "resolveReceipt").mockResolvedValueOnce(null);
    mockFeed(emptyQueue);
    vi.spyOn(reviewApi, "getExpensesFeed").mockResolvedValue({ items: [], has_more: false });
    await useReviewStore().resolveStuckReceipt(3, { category_id: 2 });
    expect(useAnalyticsStore().dirtyFlag).toBe(true);
  });

  it("marks analytics dirty after deleteReceipt()", async () => {
    vi.spyOn(receiptsApi, "deleteReceipt").mockResolvedValueOnce(null);
    mockFeed(emptyQueue);
    vi.spyOn(reviewApi, "getExpensesFeed").mockResolvedValue({ items: [], has_more: false });
    await useReviewStore().deleteReceipt(3);
    expect(useAnalyticsStore().dirtyFlag).toBe(true);
  });

  it("does not mark analytics dirty after confirmAll()", async () => {
    vi.spyOn(reviewApi, "confirmAllRules").mockResolvedValueOnce({ confirmed: 1 });
    vi.spyOn(reviewApi, "getExpensesFeed").mockResolvedValue({ items: [], has_more: false });
    const store = useReviewStore();
    store.items = [{ id: 1, is_doubtful: true }];
    store.doubtfulCount = 1;
    await store.confirmAll([1]);
    expect(useAnalyticsStore().dirtyFlag).toBe(false);
    expect(localStorage.getItem("dinary:analytics:dirty")).toBeNull();
  });
});

describe("review store: recurring and last saved", () => {
  const emptyQueue = { pending: 0, in_progress: 0, sleeping: 0, poisoned: 0 };

  it.each([
    ["updateExpense()", () => {
      vi.spyOn(expenseCorrections, "editExpense").mockResolvedValueOnce({ id: 10 });
      return useReviewStore().updateExpense(10, { category_id: 2 });
    }],
    ["deleteExpense()", () => {
      vi.spyOn(expensesApi, "deleteExpense").mockResolvedValueOnce(null);
      return useReviewStore().deleteExpense(5);
    }],
  ])("%s marks recurring dirty and rechecks the last saved expense", async (_name, action) => {
    const recheck = vi.spyOn(useLastSavedStore(), "requestCheck");
    await action();
    expect(useRecurringStore().dirtyFlag).toBe(true);
    expect(recheck).toHaveBeenCalled();
  });

  it("marks recurring dirty while receipts are still processing", async () => {
    vi.spyOn(reviewApi, "getReviewFeed").mockResolvedValue({
      items: [],
      doubtful_count: 0,
      has_more: false,
      receipts_queue: { ...emptyQueue, sleeping: 1 },
    });
    await useReviewStore().loadNextPage();
    expect(useRecurringStore().dirtyFlag).toBe(true);
  });

  it("leaves recurring clean after confirmAll()", async () => {
    vi.spyOn(reviewApi, "confirmAllRules").mockResolvedValueOnce({ confirmed: 1 });
    vi.spyOn(reviewApi, "getExpensesFeed").mockResolvedValue({ items: [], has_more: false });
    const store = useReviewStore();
    store.items = [{ id: 1, is_doubtful: true }];
    await store.confirmAll([1]);
    expect(useRecurringStore().dirtyFlag).toBe(false);
  });
});
