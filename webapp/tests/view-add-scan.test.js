import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import * as receiptsApi from "../src/api/receipts.js";
import { _resetForTest as resetFlush } from "../src/composables/flushReceiptQueue.js";
import { _resetForTest as resetStore, useReceiptQueueStore } from "../src/stores/receiptQueue.js";
import { useToastStore } from "../src/stores/toast.js";
import AddView from "../src/views/AddView.vue";

const URL_A = "https://suf.purs.gov.rs/v/?vl=SCAN1";

let wrapper;
let online;

beforeEach(async () => {
  await allure.epic("Receipts");
  await allure.feature("Frontend");
  await allure.story("Scan on the Add screen");
});

async function resetDb() {
  await resetStore();
  await new Promise((resolve) => {
    const del = indexedDB.deleteDatabase("dinary-receipts");
    del.onsuccess = del.onerror = del.onblocked = () => resolve();
  });
}

beforeEach(async () => {
  await resetDb();
  resetFlush();
  setActivePinia(createPinia());
  online = false;
  vi.spyOn(navigator, "onLine", "get").mockImplementation(() => online);
  vi.spyOn(receiptsApi, "postReceipt").mockResolvedValue({ status: "ok" });
  wrapper = mount(AddView, {
    global: {
      stubs: {
        ExpenseForm: true,
        LastSavedCard: true,
        KeyboardSaveBar: true,
        QrScanner: { name: "QrScanner", emits: ["scan", "error"], template: "<div />", methods: { start: async () => {}, stop() {} } },
      },
    },
  });
});

afterEach(async () => {
  wrapper.unmount();
  vi.restoreAllMocks();
  await resetDb();
});

// fake-indexeddb needs several turns of the event loop for one transaction.
async function settle() {
  for (let i = 0; i < 15; i++) await flushPromises();
}

async function scan(url = URL_A) {
  await wrapper.get('[data-testid="qr-btn"]').trigger("click");
  wrapper.getComponent({ name: "QrScanner" }).vm.$emit("scan", url);
  await settle();
}

const failingStore = {
  getAll: () => {
    throw new DOMException("disk failure", "DataError");
  },
  add(...args) {
    // Fails the way a full disk does: an error event on the request, then an aborted transaction.
    const request = IDBObjectStore.prototype.put.apply(this, args);
    const { transaction } = this;
    request.addEventListener("success", () => {
      Object.defineProperty(request, "error", { value: new DOMException("disk is full", "QuotaExceededError") });
      transaction.onerror({ target: request });
      transaction.abort();
    });
    return request;
  },
};

describe("scanning a receipt", () => {
  it.each([
    ["getAll", "disk failure"],
    ["add", "disk is full"],
  ])("says the scan was not saved when the queue fails on %s", async (method, reason) => {
    const broken = vi
      .spyOn(IDBObjectStore.prototype, method)
      .mockImplementation(failingStore[method]);
    await scan();
    const toast = useToastStore();
    await vi.waitFor(() =>
      expect(toast.message).toBe(`Receipt not saved, scan it again: ${reason}`),
    );
    expect(toast.type).toBe("error");
    expect(wrapper.get('[data-testid="qr-btn"]').attributes("aria-label")).toBe("Scan QR");

    broken.mockRestore();
    await scan();
    await vi.waitFor(() => expect(toast.message).toBe("Receipt queued"));
    expect(await useReceiptQueueStore().count()).toBe(1);
  });

  it("says the scan was not saved when the database does not open", async () => {
    vi.spyOn(indexedDB, "open").mockImplementation(() => {
      throw new DOMException("storage is off", "SecurityError");
    });
    await scan();
    await vi.waitFor(() =>
      expect(useToastStore().message).toBe("Receipt not saved, scan it again: storage is off"),
    );
  });

  it("counts a stored scan as saved when the queue cannot be read after it", async () => {
    const getAll = IDBObjectStore.prototype.getAll;
    let reads = 0;
    vi.spyOn(IDBObjectStore.prototype, "getAll").mockImplementation(function (...args) {
      if (reads++ > 0) throw new DOMException("disk failure", "DataError");
      return getAll.apply(this, args);
    });
    await scan();
    await vi.waitFor(() => expect(useToastStore().message).toBe("Receipt queued"));
    expect(useReceiptQueueStore().items).toHaveLength(1);
  });

  it("does not report a stored scan as lost when the sweep cannot read the queue", async () => {
    online = true;
    const getAll = IDBObjectStore.prototype.getAll;
    let reads = 0;
    vi.spyOn(IDBObjectStore.prototype, "getAll").mockImplementation(function (...args) {
      if (reads++ > 0) throw new DOMException("disk failure", "DataError");
      return getAll.apply(this, args);
    });
    await scan();
    await vi.waitFor(() =>
      expect(useToastStore().message).toBe(
        "Queued receipts could not be read and will be sent later: disk failure",
      ),
    );
    expect(receiptsApi.postReceipt).not.toHaveBeenCalled();
    expect(useReceiptQueueStore().items).toHaveLength(1);
  });

  it("queues one entry for a receipt scanned twice, also at the same moment", async () => {
    receiptsApi.postReceipt.mockReturnValue(new Promise(() => {}));
    const show = vi.spyOn(useToastStore(), "show");
    const scanner = wrapper.getComponent({ name: "QrScanner" });
    scanner.vm.$emit("scan", URL_A);
    scanner.vm.$emit("scan", URL_A);
    await vi.waitFor(() =>
      expect(show.mock.calls.map(([message]) => message).sort()).toEqual([
        "Already queued",
        "Receipt queued",
      ]),
    );
    expect(await useReceiptQueueStore().count()).toBe(1);

    await scan();
    await vi.waitFor(() => expect(show).toHaveBeenCalledTimes(3));
    expect(show).toHaveBeenLastCalledWith("Already queued", "info");
    expect(await useReceiptQueueStore().count()).toBe(1);
  });

  it("sends a scan at once while online", async () => {
    online = true;
    await scan();
    await vi.waitFor(() => expect(useToastStore().message).toContain("Receipt saved"));
    expect(receiptsApi.postReceipt).toHaveBeenCalledTimes(1);
    expect(await useReceiptQueueStore().count()).toBe(0);
  });
});
