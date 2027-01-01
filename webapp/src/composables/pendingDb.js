import { ref } from "vue";

// Errors IndexedDB throws when the browser has closed the cached connection
// under us (low-memory eviction, a long idle tab).
const DB_DISCONNECT_ERRORS = new Set([
  "InvalidStateError",
  "TransactionInactiveError",
  "AbortError",
  "UnknownError",
]);

const DB_DISCONNECT_MESSAGES = [
  /database is disconnecting/i,
  /the database connection is closing/i,
  /connection.*closed/i,
];

export function isDisconnectError(err) {
  if (!err) return false;
  if (err.name && DB_DISCONNECT_ERRORS.has(err.name)) return true;
  return DB_DISCONNECT_MESSAGES.some((re) => re.test(String(err.message ?? "")));
}

const DB_VERSION = 1;

/** Entries waiting to be sent, in one IndexedDB store with its own connection. */
export function createPendingDb(dbName, storeName) {
  let dbPromise = null;

  function open() {
    if (dbPromise) return dbPromise;
    const opening = new Promise((resolve, reject) => {
      const req = indexedDB.open(dbName, DB_VERSION);
      const forget = () => {
        if (dbPromise === opening) dbPromise = null;
      };
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains(storeName)) {
          db.createObjectStore(storeName, { keyPath: "id", autoIncrement: true });
        }
      };
      req.onsuccess = () => {
        const db = req.result;
        db.onclose = forget;
        db.onversionchange = () => {
          // Another tab requested an upgrade; close so it can proceed.
          db.close();
          forget();
        };
        resolve(db);
      };
      req.onerror = () => {
        forget();
        reject(req.error);
      };
      req.onblocked = () => {
        forget();
        reject(new Error("indexedDB open blocked"));
      };
    });
    dbPromise = opening;
    return opening;
  }

  async function runTx(mode, work) {
    const db = await open();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(storeName, mode);
      const req = work(tx.objectStore(storeName));
      tx.oncomplete = () => resolve(req.result);
      // The transaction has no error of its own until it has aborted.
      tx.onerror = (event) => reject(event.target.error ?? tx.error);
      tx.onabort = () => reject(tx.error || new Error("transaction aborted"));
    });
  }

  async function run(mode, work) {
    try {
      return await runTx(mode, work);
    } catch (err) {
      if (!isDisconnectError(err)) throw err;
      dbPromise = null;
      return runTx(mode, work);
    }
  }

  function readAll() {
    return run("readonly", (store) => store.getAll());
  }

  function read(id) {
    return run("readonly", (store) => store.get(id));
  }

  function add(entry) {
    return run("readwrite", (store) => store.add(entry));
  }

  /** Stores the entry unless one it duplicates waits already. Resolves to its id, or null. */
  function addUnlessSame(entry, isSame) {
    return run("readwrite", (store) => {
      const added = { result: null };
      const rows = store.getAll();
      rows.onsuccess = () => {
        if (rows.result.some(isSame)) return;
        const req = store.add(entry);
        req.onsuccess = () => {
          added.result = req.result;
        };
      };
      return added;
    });
  }

  function update(id, changes) {
    return run("readwrite", (store) => {
      const req = store.get(id);
      req.onsuccess = () => {
        if (req.result) store.put({ ...req.result, ...changes });
      };
      return req;
    });
  }

  function remove(id) {
    return run("readwrite", (store) => store.delete(id));
  }

  async function close() {
    const closing = dbPromise;
    dbPromise = null;
    const db = await closing?.catch(() => null);
    db?.close();
  }

  return { readAll, read, add, addUnlessSame, update, remove, close };
}

/** The entries of a pending database as a list that follows every write to it. */
export function pendingItems(db) {
  const items = ref([]);

  async function refresh() {
    items.value = await db.readAll();
    return items.value;
  }

  // The write is already stored, so a failed read must not report it as failed.
  async function showWrite(applyTo) {
    try {
      await refresh();
    } catch {
      items.value = applyTo(items.value);
    }
  }

  const without = (rows, id) => rows.filter((row) => row.id !== id);

  async function add(entry) {
    const id = await db.add(entry);
    await showWrite((rows) => [...without(rows, id), { ...entry, id }]);
  }

  /** False when an entry it duplicates waits already. */
  async function addUnlessSame(entry, isSame) {
    const id = await db.addUnlessSame(entry, isSame);
    if (id === null) return false;
    await showWrite((rows) => [...without(rows, id), { ...entry, id }]);
    return true;
  }

  async function update(id, changes) {
    await db.update(id, changes);
    await showWrite((rows) => rows.map((row) => (row.id === id ? { ...row, ...changes } : row)));
  }

  async function remove(id) {
    await db.remove(id);
    await showWrite((rows) => without(rows, id));
  }

  return { items, refresh, add, addUnlessSame, update, remove };
}
