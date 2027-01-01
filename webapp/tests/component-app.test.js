import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { mount, flushPromises } from "@vue/test-utils";
import { createPinia } from "pinia";
import App from "../src/App.vue";

vi.mock("../src/composables/reconnect.js", () => ({ RECONNECT_DELAY_MS: 0 }));
import * as catalogApi from "../src/api/catalog.js";
import * as flushReceiptQueueModule from "../src/composables/flushReceiptQueue.js";
import { _resetForTest as resetFlushReceiptQueue } from "../src/composables/flushReceiptQueue.js";
import { _resetForTest as resetFlushQueue } from "../src/composables/flushQueue.js";
import { _resetForTest, useQueueStore } from "../src/stores/queue.js";
import {
  _resetForTest as resetReceiptQueueHandle,
  useReceiptQueueStore,
} from "../src/stores/receiptQueue.js";
import { useReviewStore } from "../src/stores/review.js";
import { useCategoryTemplateStore } from "../src/stores/categoryTemplate.js";
import * as recurringApi from "../src/api/recurring.js";
import { useRecurringStore } from "../src/stores/recurring.js";
import { makeExpectation, makePayment, makePaymentRule, makeScreen } from "./_recurringFixtures.js";


beforeEach(async () => {
  await allure.epic("Infrastructure");
  await allure.feature("Frontend");
  await allure.story("App");
});

async function resetQueueDb() {
  await _resetForTest();
  await new Promise((resolve) => {
    const del = indexedDB.deleteDatabase("dinary-v2");
    del.onsuccess = del.onerror = del.onblocked = () => resolve();
    setTimeout(resolve, 1000);
  });
}

async function resetReceiptDb() {
  await resetReceiptQueueHandle();
  await new Promise((resolve) => {
    const del = indexedDB.deleteDatabase("dinary-receipts");
    del.onsuccess = del.onerror = del.onblocked = () => resolve();
    setTimeout(resolve, 200);
  });
}

// fake-indexeddb uses setImmediate for each IDB task; one flushPromises() call schedules
// its own setImmediate BEFORE those tasks are queued, so it resolves too early.
// Drain multiple rounds to let the full IDB → promise chain complete.
async function drainAsync(rounds = 20) {
  for (let i = 0; i < rounds; i++) await flushPromises();
}

let _origFetch;

beforeEach(async () => {
  await resetQueueDb();
  localStorage.clear();
  _origFetch = globalThis.fetch;
  globalThis.fetch = vi.fn(async () => ({
    ok: true,
    status: 200,
    headers: { get: () => null },
    json: async () => ({ version: "1.2.3+gabc1234" }),
  }));
  vi.spyOn(catalogApi, "fetchCatalog").mockResolvedValue({
    catalog_version: 0,
    category_groups: [],
    categories: [],
    events: [],
    tags: [],
  });
  vi.spyOn(catalogApi, "getActiveTemplate").mockResolvedValue({ active_template: "simple" });
});

afterEach(async () => {
  globalThis.fetch = _origFetch;
  vi.restoreAllMocks();
  await resetQueueDb();
});

describe("App shell", () => {
  it("renders header, expense form, action bar, and toast region", async () => {
    const wrapper = mount(App, { global: { plugins: [createPinia()] } });
    await flushPromises();
    expect(wrapper.find(".app-header").exists()).toBe(true);
    expect(wrapper.find('[data-testid="expense-form"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="qr-btn"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="save-btn"]').exists()).toBe(true);
    expect(wrapper.find('.toast').exists()).toBe(true);
  });

  it("shows the app version in the header", async () => {
    const wrapper = mount(App, { global: { plugins: [createPinia()] } });
    await flushPromises();
    expect(wrapper.find(".app-header .header-version").text()).toBe("v1.2.3+gabc1234");
  });

  it("lets the version of an unreleased commit wrap before the commit hash", async () => {
    const wrapper = mount(App, { global: { plugins: [createPinia()] } });
    await flushPromises();
    expect(wrapper.find(".header-version").element.innerHTML).toMatch(/v1\.2\.3<wbr[^>]*>\+gabc1234/);
  });

  it("hides the queue strip when the queue is empty", async () => {
    const wrapper = mount(App, { global: { plugins: [createPinia()] } });
    await flushPromises();
    expect(wrapper.find('[data-testid="queue-strip"]').exists()).toBe(false);
  });

  it("shows the offline hint when navigator.onLine is false", async () => {
    const original = Object.getOwnPropertyDescriptor(
      Object.getPrototypeOf(navigator),
      "onLine",
    );
    Object.defineProperty(navigator, "onLine", { configurable: true, get: () => false });
    try {
      const wrapper = mount(App, { global: { plugins: [createPinia()] } });
      await flushPromises();
      expect(wrapper.text()).toContain("Offline");
    } finally {
      if (original) {
        Object.defineProperty(Object.getPrototypeOf(navigator), "onLine", original);
      } else {
        Object.defineProperty(navigator, "onLine", { configurable: true, get: () => true });
      }
    }
  });

  it("opens the queue modal when the queue strip is clicked", async () => {
    // Seed an item directly via the queue store before mount so the badge appears.
    const { useQueueStore } = await import("../src/stores/queue.js");
    const pinia = createPinia();
    const wrapper = mount(App, { global: { plugins: [pinia] } });
    const queue = useQueueStore(pinia);
    await queue.enqueue({
      amount: 5,
      currency: "RSD",
      category_id: 1,
      category_name: "x",
      date: "2026-05-04",
    });
    await flushPromises();
    expect(wrapper.find('[data-testid="queue-strip"]').exists()).toBe(true);
    await wrapper.find('[data-testid="queue-strip"]').trigger("click");
    await flushPromises();
    expect(wrapper.find(".modal").exists()).toBe(true);
  });
});

describe("App — recurring tab", () => {
  it("opens the Recurring screen from its tab", async () => {
    const wrapper = mount(App, { global: { plugins: [createPinia()] } });
    await flushPromises();
    await wrapper.find('[data-testid="seg-recurring"]').trigger("click");
    await flushPromises();
    expect(wrapper.find(".recurring").exists()).toBe(true);
    expect(wrapper.find('[data-testid="expense-form"]').exists()).toBe(false);
  });
});

describe("App — recurring badge", () => {
  let wrapper = null;
  let online;

  const missed = () => makeScreen({ rules: [makePaymentRule()] });

  beforeEach(() => {
    online = true;
    vi.spyOn(navigator, "onLine", "get").mockImplementation(() => online);
  });

  afterEach(() => {
    wrapper?.unmount();
    wrapper = null;
  });

  function cacheScreen(screen, fetchedAt = Date.now()) {
    localStorage.setItem("dinary:recurring:v3", JSON.stringify(screen));
    localStorage.setItem("dinary:recurring:fetchedAt", String(fetchedAt));
  }

  async function mountApp() {
    wrapper = mount(App, { global: { plugins: [createPinia()] } });
    await drainAsync();
  }

  const badge = () => wrapper.find('[data-testid="seg-recurring"] .seg-badge');

  it("fetches the lists on a cold start and flags a missed payment of a reminder", async () => {
    const fetch = vi.spyOn(recurringApi, "fetchRecurring").mockResolvedValue(missed());
    await mountApp();
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(badge().text()).toBe("!");
  });

  it("does not flag a missed payment that was only learned", async () => {
    const learned = makePayment({ status: "missing", expectations: [makeExpectation({ status: "missing" })] });
    vi.spyOn(recurringApi, "fetchRecurring").mockResolvedValue(makeScreen({ worth_checking: [learned] }));
    await mountApp();
    expect(badge().exists()).toBe(false);
  });

  it("shows the badge from a fresh copy without a request", async () => {
    cacheScreen(missed());
    const fetch = vi.spyOn(recurringApi, "fetchRecurring").mockResolvedValue(makeScreen());
    await mountApp();
    expect(fetch).not.toHaveBeenCalled();
    expect(badge().exists()).toBe(true);
  });

  it("shows a cached copy offline without a request", async () => {
    online = false;
    cacheScreen(missed(), Date.now() - 2 * 24 * 60 * 60 * 1000);
    const fetch = vi.spyOn(recurringApi, "fetchRecurring").mockResolvedValue(makeScreen());
    await mountApp();
    expect(fetch).not.toHaveBeenCalled();
    expect(badge().exists()).toBe(true);
  });

  it("refetches a copy older than a day on return to the app", async () => {
    cacheScreen(missed());
    const fetch = vi.spyOn(recurringApi, "fetchRecurring").mockResolvedValue(makeScreen());
    await mountApp();
    localStorage.setItem("dinary:recurring:fetchedAt", "1");
    useRecurringStore().lastFetchedAt = 1;
    document.dispatchEvent(new Event("visibilitychange"));
    await drainAsync();
    // Apps left mounted by earlier tests answer the same event, so only this one's result counts.
    expect(fetch).toHaveBeenCalled();
    expect(useRecurringStore().lastFetchedAt).toBeGreaterThan(1);
    expect(badge().exists()).toBe(false);
  });

  it("refetches after a change and on reconnect", async () => {
    cacheScreen(missed());
    const fetch = vi.spyOn(recurringApi, "fetchRecurring").mockResolvedValue(makeScreen());
    await mountApp();
    useRecurringStore().markDirty();
    await drainAsync();
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(badge().exists()).toBe(false);
    useRecurringStore().markDirty();
    online = false;
    window.dispatchEvent(new Event("offline"));
    await drainAsync();
    expect(fetch).toHaveBeenCalledTimes(1);
    online = true;
    window.dispatchEvent(new Event("online"));
    await drainAsync();
    expect(fetch).toHaveBeenCalledTimes(2);
  });
});

describe("App onScan — receipt flow", () => {
  it("queues receipt and shows 'Receipt queued' toast without prefilling the expense form", async () => {
    vi.spyOn(flushReceiptQueueModule, "flushReceiptQueue").mockResolvedValue();

    const { useReceiptQueueStore } = await import("../src/stores/receiptQueue.js");
    const pinia = createPinia();
    const wrapper = mount(App, { global: { plugins: [pinia] } });
    await flushPromises();

    const receiptStore = useReceiptQueueStore(pinia);
    const enqueueSpy = vi.spyOn(receiptStore, "enqueue").mockResolvedValue();

    const scanner = wrapper.findComponent({ name: "QrScanner" });
    await scanner.vm.$emit("scan", "https://suf.purs.gov.rs/v/?vl=TESTRECEIPT");
    await flushPromises();

    expect(enqueueSpy).toHaveBeenCalledWith("https://suf.purs.gov.rs/v/?vl=TESTRECEIPT");
    expect(wrapper.text()).toContain("Receipt queued");
    // Expense form amount must remain empty — receipt data must NOT be prefilled.
    expect(wrapper.find("[data-testid='amount-input']").element.value).toBe("");
  });

  it("does not dispatch dinary:receipt-parsed when scanning a valid receipt", async () => {
    vi.spyOn(flushReceiptQueueModule, "flushReceiptQueue").mockResolvedValue();

    const { useReceiptQueueStore } = await import("../src/stores/receiptQueue.js");
    const pinia = createPinia();
    const wrapper = mount(App, { global: { plugins: [pinia] } });
    await flushPromises();

    const receiptStore = useReceiptQueueStore(pinia);
    vi.spyOn(receiptStore, "enqueue").mockResolvedValue();

    const received = [];
    window.addEventListener("dinary:receipt-parsed", (e) => received.push(e));

    const scanner = wrapper.findComponent({ name: "QrScanner" });
    await scanner.vm.$emit("scan", "https://suf.purs.gov.rs/v/?vl=TESTRECEIPT");
    await flushPromises();

    expect(received).toHaveLength(0);
    window.removeEventListener("dinary:receipt-parsed", (e) => received.push(e));
  });
});

describe("App flush triggers — receipt queue", () => {
  beforeEach(async () => {
    resetFlushReceiptQueue();
    await resetReceiptDb();
  });

  afterEach(async () => {
    await resetReceiptDb();
  });

  it("startup: mounts with queued receipt and is online → receipt delivered", async () => {
    // happy-dom defaults navigator.onLine to false; force it true so init() flushes.
    const onlineDesc = Object.getOwnPropertyDescriptor(
      Object.getPrototypeOf(navigator),
      "onLine",
    );
    Object.defineProperty(navigator, "onLine", { configurable: true, get: () => true });
    try {
      const pinia = createPinia();
      const receiptStore = useReceiptQueueStore(pinia);
      await receiptStore.enqueue("https://suf.purs.gov.rs/v/?vl=STARTUP1");

      mount(App, { global: { plugins: [pinia] } });

      await vi.waitFor(() => expect(receiptStore.items).toHaveLength(0));
    } finally {
      if (onlineDesc) {
        Object.defineProperty(Object.getPrototypeOf(navigator), "onLine", onlineDesc);
      } else {
        Object.defineProperty(navigator, "onLine", { configurable: true, get: () => false });
      }
    }
  });

  it.each([
    ["at once after one failed read", 1],
    ["on the retry timer after two failed reads", 2],
  ])("startup: queued entries are sent %s of the queues", async (_name, failures) => {
    resetFlushQueue();
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(true);
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
    const pinia = createPinia();
    const queue = useQueueStore(pinia);
    const receiptQueue = useReceiptQueueStore(pinia);
    await queue.enqueue({ amount: 1, category_id: 10, date: "2026-05-04" });
    await receiptQueue.enqueue("https://suf.purs.gov.rs/v/?vl=FAILEDREAD");
    for (const store of [queue, receiptQueue]) {
      store.items = [];
      const refresh = vi.spyOn(store, "refresh");
      for (let i = 0; i < failures; i++) refresh.mockRejectedValueOnce(new Error("storage failed"));
    }

    // LastSavedCard reads the queue too and would use up one of the failures.
    const wrapper = mount(App, { global: { plugins: [pinia], stubs: { LastSavedCard: true } } });
    try {
      await drainAsync();
      if (failures > 1) {
        expect(await queue.count()).toBe(1);
        expect(await receiptQueue.count()).toBe(1);
        vi.advanceTimersByTime(30_000);
      }
      await vi.waitFor(async () => {
        expect(await queue.count()).toBe(0);
        expect(await receiptQueue.count()).toBe(0);
      });
    } finally {
      wrapper.unmount();
      vi.useRealTimers();
    }
  });

  it("online event → queued receipt delivered on reconnect", async () => {
    const onlineDesc = Object.getOwnPropertyDescriptor(
      Object.getPrototypeOf(navigator),
      "onLine",
    );
    Object.defineProperty(navigator, "onLine", { configurable: true, get: () => false });
    try {
      const pinia = createPinia();
      mount(App, { global: { plugins: [pinia] } });
      await drainAsync();

      const receiptStore = useReceiptQueueStore(pinia);
      await receiptStore.enqueue("https://suf.purs.gov.rs/v/?vl=ONLINE1");
      expect(receiptStore.items).toHaveLength(1);

      Object.defineProperty(navigator, "onLine", { configurable: true, get: () => true });
      window.dispatchEvent(new Event("online"));

      await vi.waitFor(() => expect(receiptStore.items).toHaveLength(0));
    } finally {
      if (onlineDesc) {
        Object.defineProperty(Object.getPrototypeOf(navigator), "onLine", onlineDesc);
      } else {
        Object.defineProperty(navigator, "onLine", { configurable: true, get: () => true });
      }
    }
  });

  it("real enqueue: scan with no enqueue spy → enqueue called with scanned URL", async () => {
    const onlineDesc = Object.getOwnPropertyDescriptor(
      Object.getPrototypeOf(navigator),
      "onLine",
    );
    Object.defineProperty(navigator, "onLine", { configurable: true, get: () => false });
    try {
      const pinia = createPinia();
      const wrapper = mount(App, { global: { plugins: [pinia] } });
      await drainAsync();

      const receiptStore = useReceiptQueueStore(pinia);
      const enqueueSpy = vi.spyOn(receiptStore, "enqueue");

      const scanner = wrapper.findComponent({ name: "QrScanner" });
      await scanner.vm.$emit("scan", "https://suf.purs.gov.rs/v/?vl=REALENQUEUE");
      await flushPromises();

      expect(enqueueSpy).toHaveBeenCalledWith("https://suf.purs.gov.rs/v/?vl=REALENQUEUE");
    } finally {
      if (onlineDesc) {
        Object.defineProperty(Object.getPrototypeOf(navigator), "onLine", onlineDesc);
      } else {
        Object.defineProperty(navigator, "onLine", { configurable: true, get: () => true });
      }
    }
  });
});

describe("App review probe — dirty review cache", () => {
  let wrapper = null;

  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    if (wrapper) {
      wrapper.unmount();
      wrapper = null;
    }
  });

  function mountWithSpy(pinaInstance, online) {
    if (online !== undefined) {
      Object.defineProperty(navigator, "onLine", { configurable: true, get: () => online });
    }
    const reviewStore = useReviewStore(pinaInstance);
    const loadSpy = vi.spyOn(reviewStore, "loadIfNeeded").mockResolvedValue();
    wrapper = mount(App, { global: { plugins: [pinaInstance] } });
    return loadSpy;
  }

  function restoreOnline() {
    const origDesc = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(navigator), "onLine");
    if (origDesc) {
      Object.defineProperty(Object.getPrototypeOf(navigator), "onLine", origDesc);
    } else {
      Object.defineProperty(navigator, "onLine", { configurable: true, get: () => false });
    }
  }

  it("init(): calls loadIfNeeded when online and dirty", async () => {
    localStorage.setItem("dinary:review:dirty", "1");
    const pinia = createPinia();
    const loadSpy = mountWithSpy(pinia, true);
    try {
      await drainAsync();
      expect(loadSpy).toHaveBeenCalledTimes(1);
    } finally {
      restoreOnline();
    }
  });

  it("init(): skips loadIfNeeded when dirty but offline", async () => {
    localStorage.setItem("dinary:review:dirty", "1");
    const pinia = createPinia();
    const loadSpy = mountWithSpy(pinia, false);
    await drainAsync();
    expect(loadSpy).not.toHaveBeenCalled();
  });

  it("init(): skips loadIfNeeded when online but not dirty", async () => {
    const pinia = createPinia();
    const loadSpy = mountWithSpy(pinia, true);
    try {
      await drainAsync();
      expect(loadSpy).not.toHaveBeenCalled();
    } finally {
      restoreOnline();
    }
  });

  it("visibilitychange: calls loadIfNeeded when visible, online, and dirty", async () => {
    localStorage.setItem("dinary:review:dirty", "1");
    const origVisDesc = Object.getOwnPropertyDescriptor(document, "visibilityState");
    const pinia = createPinia();
    const loadSpy = mountWithSpy(pinia, true);
    try {
      await drainAsync();
      loadSpy.mockClear();

      Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "visible" });
      document.dispatchEvent(new Event("visibilitychange"));
      await drainAsync();

      expect(loadSpy).toHaveBeenCalledTimes(1);
    } finally {
      restoreOnline();
      if (origVisDesc) {
        Object.defineProperty(document, "visibilityState", origVisDesc);
      } else {
        delete document.visibilityState;
      }
    }
  });

  it("visibilitychange: skips when document is hidden", async () => {
    localStorage.setItem("dinary:review:dirty", "1");
    const origVisDesc = Object.getOwnPropertyDescriptor(document, "visibilityState");
    const pinia = createPinia();
    const loadSpy = mountWithSpy(pinia, true);
    try {
      await drainAsync();
      loadSpy.mockClear();

      Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "hidden" });
      document.dispatchEvent(new Event("visibilitychange"));
      await drainAsync();

      expect(loadSpy).not.toHaveBeenCalled();
    } finally {
      restoreOnline();
      if (origVisDesc) {
        Object.defineProperty(document, "visibilityState", origVisDesc);
      } else {
        delete document.visibilityState;
      }
    }
  });

  it("visibilitychange: skips when offline", async () => {
    localStorage.setItem("dinary:review:dirty", "1");
    const origVisDesc = Object.getOwnPropertyDescriptor(document, "visibilityState");
    const pinia = createPinia();
    const loadSpy = mountWithSpy(pinia, false);
    try {
      await drainAsync();
      loadSpy.mockClear();

      Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "visible" });
      document.dispatchEvent(new Event("visibilitychange"));
      await drainAsync();

      expect(loadSpy).not.toHaveBeenCalled();
    } finally {
      if (origVisDesc) {
        Object.defineProperty(document, "visibilityState", origVisDesc);
      } else {
        delete document.visibilityState;
      }
    }
  });

  it("visibilitychange: skips when not dirty", async () => {
    const origVisDesc = Object.getOwnPropertyDescriptor(document, "visibilityState");
    const pinia = createPinia();
    const loadSpy = mountWithSpy(pinia, true);
    try {
      await drainAsync();
      loadSpy.mockClear();

      Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "visible" });
      document.dispatchEvent(new Event("visibilitychange"));
      await drainAsync();

      expect(loadSpy).not.toHaveBeenCalled();
    } finally {
      restoreOnline();
      if (origVisDesc) {
        Object.defineProperty(document, "visibilityState", origVisDesc);
      } else {
        delete document.visibilityState;
      }
    }
  });

  it("visibilitychange: probes and syncs isOnline when navigator.onLine=true but isOnline.value=false", async () => {
    localStorage.setItem("dinary:review:dirty", "1");
    const origVisDesc = Object.getOwnPropertyDescriptor(document, "visibilityState");
    // Mount offline so isOnline.value = false
    const pinia = createPinia();
    const loadSpy = mountWithSpy(pinia, false);
    await drainAsync();
    loadSpy.mockClear();

    // Navigator reconnects without firing the 'online' event (iOS behaviour)
    Object.defineProperty(navigator, "onLine", { configurable: true, get: () => true });

    let syntheticOnlineFired = false;
    const onlineListener = () => { syntheticOnlineFired = true; };
    window.addEventListener("online", onlineListener);
    try {
      Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "visible" });
      document.dispatchEvent(new Event("visibilitychange"));
      await drainAsync();

      expect(loadSpy).toHaveBeenCalled();
      expect(syntheticOnlineFired).toBe(true);
    } finally {
      window.removeEventListener("online", onlineListener);
      restoreOnline();
      if (origVisDesc) {
        Object.defineProperty(document, "visibilityState", origVisDesc);
      } else {
        delete document.visibilityState;
      }
    }
  });

  it("online watcher: calls loadIfNeeded when coming online with dirty flag", async () => {
    localStorage.setItem("dinary:review:dirty", "1");
    const pinia = createPinia();
    const loadSpy = mountWithSpy(pinia, false);
    await drainAsync(); // mount + init with real timers
    loadSpy.mockClear();

    // Switch to fake timers AFTER mount so IDB/init real timers are unaffected.
    vi.useFakeTimers();
    try {
      window.dispatchEvent(new Event("online"));
      await flushPromises(); // Vue watch fires → schedules fake setTimeout(fn, 0)
      vi.advanceTimersByTime(1); // fire the reconnect timer
      await flushPromises(); // drain loadIfNeeded

      expect(loadSpy).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("App — category template gating", () => {
  it("renders neither onboarding nor header/main while activeTemplate is unresolved", async () => {
    let resolveActive;
    vi.spyOn(catalogApi, "getActiveTemplate").mockReturnValue(
      new Promise((resolve) => { resolveActive = resolve; }),
    );

    const wrapper = mount(App, { global: { plugins: [createPinia()] } });
    await flushPromises();

    expect(wrapper.find('[data-testid="onboarding-template"]').exists()).toBe(false);
    expect(wrapper.find(".app-header").exists()).toBe(false);
    expect(wrapper.find(".app-main").exists()).toBe(false);

    resolveActive({ active_template: "simple" });
    await flushPromises();
  });

  it("renders OnboardingTemplate in place of header+main when activeTemplate is null", async () => {
    vi.spyOn(catalogApi, "getActiveTemplate").mockResolvedValue({ active_template: null });
    vi.spyOn(catalogApi, "listTemplates").mockResolvedValue([]);

    const wrapper = mount(App, { global: { plugins: [createPinia()] } });
    await flushPromises();

    expect(wrapper.find('[data-testid="onboarding-template"]').exists()).toBe(true);
    expect(wrapper.find(".app-header").exists()).toBe(false);
    expect(wrapper.find(".app-main").exists()).toBe(false);
  });

  it("renders the normal app when activeTemplate is a template code", async () => {
    vi.spyOn(catalogApi, "getActiveTemplate").mockResolvedValue({ active_template: "simple" });

    const wrapper = mount(App, { global: { plugins: [createPinia()] } });
    await flushPromises();

    expect(wrapper.find('[data-testid="onboarding-template"]').exists()).toBe(false);
    expect(wrapper.find(".app-header").exists()).toBe(true);
    expect(wrapper.find(".app-main").exists()).toBe(true);
  });

  it("renders the app offline from a cached catalog while the active template is still unresolved", async () => {
    // Returning install (e.g. first launch after upgrade) whose active-template
    // fetch never lands because it's offline. A cached catalog snapshot must be
    // enough to render the app instead of a permanent blank screen.
    localStorage.setItem(
      "dinary:catalog:v1",
      JSON.stringify({
        catalog_version: 0,
        category_groups: [],
        categories: [],
        events: [],
        tags: [],
        frequent_categories: [],
      }),
    );
    vi.spyOn(catalogApi, "getActiveTemplate").mockReturnValue(new Promise(() => {}));

    const wrapper = mount(App, { global: { plugins: [createPinia()] } });
    await flushPromises();

    expect(wrapper.find('[data-testid="onboarding-template"]').exists()).toBe(false);
    expect(wrapper.find(".app-header").exists()).toBe(true);
    expect(wrapper.find(".app-main").exists()).toBe(true);
  });
});

describe("App — out-of-set nudge banner", () => {
  beforeEach(() => {
    localStorage.removeItem("dinary:catalog:nudgeActive");
    vi.spyOn(catalogApi, "listTemplates").mockResolvedValue([]);
  });

  it("hides the nudge strip when showSetNudge is false", async () => {
    const wrapper = mount(App, { global: { plugins: [createPinia()] } });
    await flushPromises();

    expect(wrapper.find('[data-testid="nudge-strip"]').exists()).toBe(false);
  });

  it("shows the nudge strip when showSetNudge is true", async () => {
    const pinia = createPinia();
    const templates = useCategoryTemplateStore(pinia);
    templates.setSetNudge(true);

    const wrapper = mount(App, { global: { plugins: [pinia] } });
    await flushPromises();

    expect(wrapper.find('[data-testid="nudge-strip"]').exists()).toBe(true);
    expect(wrapper.text()).toContain("You often add categories outside your set.");
  });

  it("'Switch category set' opens the template-switch sheet and clears the flag", async () => {
    const pinia = createPinia();
    const templates = useCategoryTemplateStore(pinia);
    templates.setSetNudge(true);

    const wrapper = mount(App, { global: { plugins: [pinia] } });
    await flushPromises();

    await wrapper.find('[data-testid="nudge-switch-btn"]').trigger("click");
    await flushPromises();

    expect(templates.switchOpen).toBe(true);
    expect(templates.showSetNudge).toBe(false);
    expect(wrapper.find('[data-testid="nudge-strip"]').exists()).toBe(false);
  });

  it("dismiss clears the flag without opening the template-switch sheet", async () => {
    const pinia = createPinia();
    const templates = useCategoryTemplateStore(pinia);
    templates.setSetNudge(true);

    const wrapper = mount(App, { global: { plugins: [pinia] } });
    await flushPromises();

    await wrapper.find('[data-testid="nudge-dismiss-btn"]').trigger("click");
    await flushPromises();

    expect(templates.showSetNudge).toBe(false);
    expect(templates.switchOpen).toBe(false);
    expect(wrapper.find('[data-testid="nudge-strip"]').exists()).toBe(false);
  });
});
