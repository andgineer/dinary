import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { setActivePinia, createPinia } from "pinia";
import { useQueueStore, _resetForTest } from "../src/stores/queue.js";

beforeEach(async () => {
  await allure.epic("Expenses");
  await allure.feature("Frontend");
  await allure.story("Queue store");
});

async function resetQueueDb() {
  await _resetForTest();
  await new Promise((resolve) => {
    const del = indexedDB.deleteDatabase("dinary-v2");
    del.onsuccess = del.onerror = del.onblocked = () => resolve();
    setTimeout(resolve, 1000);
  });
}

beforeEach(async () => {
  setActivePinia(createPinia());
  await resetQueueDb();
});

afterEach(async () => {
  vi.restoreAllMocks();
  await resetQueueDb();
});

describe("queue store: enqueue / list / remove", () => {
  it("enqueue persists item and exposes it via items", async () => {
    const store = useQueueStore();
    await store.enqueue({ amount: 100, currency: "RSD", date: "2026-05-04" });
    expect(store.items).toHaveLength(1);
    expect(store.items[0]).toMatchObject({ amount: 100, currency: "RSD" });
    expect(store.items[0].client_expense_id).toBeTypeOf("string");
    expect(store.items[0].queued_at).toBeTypeOf("number");
  });

  it("preserves client_expense_id when caller supplies one", async () => {
    const store = useQueueStore();
    await store.enqueue({
      client_expense_id: "fixed-id",
      amount: 1,
      currency: "RSD",
      date: "2026-05-04",
    });
    expect(store.items[0].client_expense_id).toBe("fixed-id");
  });

  it("multiple enqueues accumulate; remove deletes by id", async () => {
    const store = useQueueStore();
    await store.enqueue({ amount: 1, currency: "RSD", date: "2026-01-01" });
    await store.enqueue({ amount: 2, currency: "RSD", date: "2026-01-02" });
    await store.enqueue({ amount: 3, currency: "RSD", date: "2026-01-03" });
    expect(await store.count()).toBe(3);

    const target = store.items[1];
    await store.remove(target.id);
    expect(store.items.map((i) => i.amount).sort()).toEqual([1, 3]);
  });

  it("update changes the given fields and keeps the rest of the item", async () => {
    const store = useQueueStore();
    await store.enqueue({ amount: 100, currency: "RSD", date: "2026-05-04" });
    const before = { ...store.items[0] };
    await store.update(before.id, { comment: "edited" });
    expect(store.items).toEqual([{ ...before, comment: "edited" }]);
  });

  it("update does not bring back an item removed meanwhile", async () => {
    const store = useQueueStore();
    await store.enqueue({ amount: 100, currency: "RSD", date: "2026-05-04" });
    const { id } = store.items[0];
    await store.remove(id);
    await store.update(id, { comment: "edited" });
    expect(store.items).toEqual([]);
  });

  it("refresh re-reads from IndexedDB", async () => {
    const store = useQueueStore();
    await store.enqueue({ amount: 5, currency: "RSD", date: "2026-05-04" });
    store.items = [];
    await store.refresh();
    expect(store.items).toHaveLength(1);
  });
});

describe("queue store: Bug #4 — disconnect-and-retry", () => {
  it("retries once after an InvalidStateError and succeeds", async () => {
    const store = useQueueStore();
    await store.enqueue({ amount: 1, currency: "RSD", date: "2026-01-01" });

    // Simulate the cached IndexedDB connection being unexpectedly
    // closed: monkeypatch transaction() to throw InvalidStateError on
    // first call, then restore. The store's withDb helper must drop
    // the cached _dbPromise, reopen, and complete the second attempt.
    const original = IDBDatabase.prototype.transaction;
    let calls = 0;
    IDBDatabase.prototype.transaction = function patched(...args) {
      calls += 1;
      if (calls === 1) {
        const err = new Error("Database is disconnecting");
        err.name = "InvalidStateError";
        throw err;
      }
      return original.apply(this, args);
    };

    try {
      await store.enqueue({ amount: 2, currency: "RSD", date: "2026-01-01" });
    } finally {
      IDBDatabase.prototype.transaction = original;
    }

    expect(calls).toBeGreaterThanOrEqual(2);
    expect(store.items.map((i) => i.amount).sort()).toEqual([1, 2]);
  });

});

describe("queue store: enqueue result", () => {
  it("returns the client_expense_id it stored", async () => {
    const store = useQueueStore();
    const id = await store.enqueue({ amount: 1, currency: "RSD", date: "2026-01-01" });
    expect(store.items[0].client_expense_id).toBe(id);
  });
});

function failReadsOnce() {
  vi.spyOn(IDBObjectStore.prototype, "getAll").mockImplementationOnce(() => {
    throw new DOMException("read failed", "DataError");
  });
}

describe("queue store: a write whose following read fails", () => {
  const rejected = { amount: 1, currency: "RSD", category_id: 7, send_error: "Hidden category_id: 7" };

  it("counts as saved, and the next read shows the stored entry", async () => {
    const store = useQueueStore();
    await store.enqueue({ amount: 1, currency: "RSD" });
    failReadsOnce();
    const clientId = await store.enqueue({ amount: 2, currency: "RSD" });
    expect(store.items[1]).toMatchObject({ amount: 2, client_expense_id: clientId });
    const shown = [...store.items];
    expect(await store.refresh()).toEqual(shown);
  });

  it("counts as corrected", async () => {
    const store = useQueueStore();
    await store.enqueue(rejected);
    const before = { ...store.items[0] };
    failReadsOnce();
    expect(await store.correct(before.id, { amount: 2 })).toBe(true);
    const corrected = [{ ...before, amount: 2, send_error: undefined }];
    expect(store.items).toEqual(corrected);
    expect(await store.refresh()).toEqual(corrected);
  });

  it("counts as discarded", async () => {
    const store = useQueueStore();
    await store.enqueue(rejected);
    failReadsOnce();
    expect(await store.discard(store.items[0].id)).toBe(true);
    expect(store.items).toEqual([]);
    expect(await store.refresh()).toEqual([]);
  });
});

describe("queue store: correcting and discarding", () => {
  const rejected = { amount: 1, currency: "RSD", category_id: 7, send_error: "Hidden category_id: 7" };

  it("correct replaces the values under the same ids and clears the error", async () => {
    const store = useQueueStore();
    await store.enqueue(rejected);
    const before = { ...store.items[0] };
    expect(await store.correct(before.id, { amount: 2, category_id: 8 })).toBe(true);
    expect(store.items).toEqual([{ ...before, amount: 2, category_id: 8, send_error: undefined }]);
  });

  it("neither brings back an entry that has left the queue", async () => {
    const store = useQueueStore();
    await store.enqueue(rejected);
    const { id } = store.items[0];
    expect(await store.discard(id)).toBe(true);
    expect(await store.discard(id)).toBe(false);
    expect(await store.correct(id, { amount: 2 })).toBe(false);
    expect(store.items).toEqual([]);
  });

  it("waits for work on the same entry, also when that work fails, but not for another entry", async () => {
    const store = useQueueStore();
    await store.enqueue(rejected);
    await store.enqueue({ ...rejected, amount: 5 });
    const [first, second] = store.items;
    let fail;
    const sending = store.withEntry(first.id, () => new Promise((_, reject) => (fail = reject)));
    sending.catch(() => {});
    const corrected = store.correct(first.id, { amount: 2 });
    expect(await store.discard(second.id)).toBe(true);
    expect(store.items[0].amount).toBe(1);
    fail(new Error("network down"));
    await expect(sending).rejects.toThrow("network down");
    expect(await corrected).toBe(true);
    expect(store.items[0].amount).toBe(2);
  });
});
