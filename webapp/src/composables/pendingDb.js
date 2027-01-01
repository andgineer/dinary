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
      tx.onerror = () => reject(tx.error);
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

  return { readAll, read, add, update, remove, close };
}
