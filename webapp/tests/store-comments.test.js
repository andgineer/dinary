import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createPinia, setActivePinia } from "pinia";
import * as expensesApi from "../src/api/expenses.js";
import { useCommentsStore } from "../src/stores/comments.js";
import { useQueueStore } from "../src/stores/queue.js";

beforeEach(async () => {
  await allure.epic("Expenses");
  await allure.feature("Frontend");
  await allure.story("Comment suggestions store");
});

const VOCAB = {
  as_of: "2026-06-01",
  half_life_days: 90,
  comments: [{ text: "Lunch", score: 2, uses: 2, last_used: "2026-05-30", categories: { 10: 2 } }],
};

function mockOnLine(value) {
  Object.defineProperty(navigator, "onLine", { configurable: true, get: () => value });
}

beforeEach(() => {
  localStorage.clear();
  setActivePinia(createPinia());
  mockOnLine(true);
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  delete navigator.onLine;
});

describe("comments store", () => {
  it("fetches the vocabulary when nothing is cached and stores it", async () => {
    const fetchSpy = vi.spyOn(expensesApi, "fetchCommentVocabulary").mockResolvedValue(VOCAB);
    const store = useCommentsStore();
    await store.loadIfNeeded();
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(store.entries).toEqual(VOCAB.comments);
    expect(store.asOf).toBe("2026-06-01");
    expect(JSON.parse(localStorage.getItem("dinary:comments:v1")).comments).toEqual(VOCAB.comments);
  });

  it("serves the cached copy without a request while fresh, also after a reload", async () => {
    const fetchSpy = vi.spyOn(expensesApi, "fetchCommentVocabulary").mockResolvedValue(VOCAB);
    await useCommentsStore().loadIfNeeded();
    setActivePinia(createPinia());
    const reloaded = useCommentsStore();
    await reloaded.loadIfNeeded();
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(reloaded.entries[0].text).toBe("Lunch");
  });

  it("refetches once marked dirty", async () => {
    const fetchSpy = vi.spyOn(expensesApi, "fetchCommentVocabulary").mockResolvedValue(VOCAB);
    const store = useCommentsStore();
    await store.loadIfNeeded();
    store.markDirty();
    await store.loadIfNeeded();
    expect(fetchSpy).toHaveBeenCalledTimes(2);
    expect(store.dirtyFlag).toBe(false);
  });

  it("shares one request between concurrent loads", async () => {
    const fetchSpy = vi.spyOn(expensesApi, "fetchCommentVocabulary").mockResolvedValue(VOCAB);
    const store = useCommentsStore();
    await Promise.all([store.loadIfNeeded(), store.loadIfNeeded()]);
    expect(fetchSpy).toHaveBeenCalledTimes(1);
  });

  it("does not fetch offline and keeps the cached list", async () => {
    localStorage.setItem("dinary:comments:v1", JSON.stringify(VOCAB));
    const fetchSpy = vi.spyOn(expensesApi, "fetchCommentVocabulary");
    mockOnLine(false);
    const store = useCommentsStore();
    await store.loadIfNeeded();
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(store.entries[0].text).toBe("Lunch");
  });

  it("propagates a failed fetch and stays stale", async () => {
    vi.spyOn(expensesApi, "fetchCommentVocabulary").mockRejectedValue(new Error("boom"));
    const store = useCommentsStore();
    await expect(store.loadIfNeeded()).rejects.toThrow("boom");
    expect(store.lastFetchedAt).toBeNull();
  });

  it("adds comments of expenses still in the offline queue", async () => {
    vi.spyOn(expensesApi, "fetchCommentVocabulary").mockResolvedValue(VOCAB);
    useQueueStore().items = [
      { comment: "lunch", category_id: 11, expense_datetime: "2026-06-01T12:00:00+02:00" },
      { comment: "", category_id: 11, expense_datetime: "2026-06-01T12:00:00+02:00" },
    ];
    const store = useCommentsStore();
    await store.loadIfNeeded();
    expect(store.entries).toHaveLength(1);
    expect(store.entries[0]).toMatchObject({ text: "lunch", score: 3, uses: 3, last_used: "2026-06-01" });
    expect(store.entries[0].categories).toEqual({ 10: 2, 11: 1 });
  });

  it("records a local use and persists it", () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(2026, 5, 1, 12));
    const store = useCommentsStore();
    store.noteUsed("Gym", 4, "2026-06-01T08:00:00+02:00");
    expect(store.entries).toEqual([
      { text: "Gym", score: 1, uses: 1, last_used: "2026-06-01", categories: { 4: 1 } },
    ]);
    expect(store.asOf).toBe("2026-06-01");
    expect(JSON.parse(localStorage.getItem("dinary:comments:v1")).comments).toHaveLength(1);
  });

  it("weighs a local use against the day of the cached vocabulary", () => {
    localStorage.setItem("dinary:comments:v1", JSON.stringify(VOCAB));
    const store = useCommentsStore();
    store.noteUsed("lunch", 10, "2026-08-30");
    expect(store.entries[0].score).toBeCloseTo(4);
  });
});
