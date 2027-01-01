import { describe, it, expect, beforeEach, afterEach } from "vitest";
import { createPendingDb, isDisconnectError } from "../src/composables/pendingDb.js";

const NAMES = ["pending-db-a", "pending-db-b"];
let dbs;

beforeEach(async () => {
  await allure.epic("Expenses");
  await allure.feature("Frontend");
  await allure.story("Pending entries database");
  dbs = NAMES.map((name) => createPendingDb(name, "entries"));
});

afterEach(async () => {
  for (const [i, db] of dbs.entries()) {
    await db.close();
    await new Promise((resolve) => {
      const del = indexedDB.deleteDatabase(NAMES[i]);
      del.onsuccess = del.onerror = del.onblocked = () => resolve();
    });
  }
});

describe("createPendingDb", () => {
  it("keeps separate entries and connections per database", async () => {
    const [a, b] = dbs;
    await a.add({ value: "a" });
    await b.add({ value: "b" });
    await a.close();

    expect(await b.readAll()).toEqual([{ id: 1, value: "b" }]);
    expect(await a.readAll()).toEqual([{ id: 1, value: "a" }]);
  });

  it("changes and removes single entries", async () => {
    const [a] = dbs;
    await a.add({ value: "one", kept: true });
    await a.add({ value: "two" });
    await a.update(1, { value: "changed" });
    await a.remove(2);
    await a.update(2, { value: "ghost" });

    expect(await a.readAll()).toEqual([{ id: 1, value: "changed", kept: true }]);
  });

  it("reopens the database once after a disconnect, and only for a disconnect", async () => {
    const [a] = dbs;
    await a.add({ value: "one" });
    const original = IDBDatabase.prototype.transaction;
    const failWith = (name, times) => {
      let left = times;
      IDBDatabase.prototype.transaction = function patched(...args) {
        if (left-- > 0) throw Object.assign(new Error("x"), { name });
        return original.apply(this, args);
      };
    };
    try {
      failWith("InvalidStateError", 1);
      expect(await a.readAll()).toHaveLength(1);
      failWith("InvalidStateError", 2);
      await expect(a.readAll()).rejects.toThrow("x");
      failWith("DataError", 1);
      await expect(a.readAll()).rejects.toThrow("x");
    } finally {
      IDBDatabase.prototype.transaction = original;
    }
  });
});

describe("isDisconnectError", () => {
  it("matches the IndexedDB disconnect error names", () => {
    for (const name of [
      "InvalidStateError",
      "TransactionInactiveError",
      "AbortError",
      "UnknownError",
    ]) {
      const err = new Error("x");
      err.name = name;
      expect(isDisconnectError(err)).toBe(true);
    }
  });

  it("matches the disconnect-style error messages", () => {
    expect(isDisconnectError(new Error("Database is disconnecting"))).toBe(true);
    expect(isDisconnectError(new Error("the database connection is closing"))).toBe(true);
    expect(isDisconnectError(new Error("connection was closed"))).toBe(true);
  });

  it("rejects unrelated errors so they bubble up to the caller", () => {
    expect(isDisconnectError(null)).toBe(false);
    expect(isDisconnectError(new Error("anything else"))).toBe(false);
    const err = new Error("boom");
    err.name = "DataError";
    expect(isDisconnectError(err)).toBe(false);
    err.name = "ConstraintError";
    expect(isDisconnectError(err)).toBe(false);
  });
});
