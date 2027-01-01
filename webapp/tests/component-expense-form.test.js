import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { mount, flushPromises, enableAutoUnmount } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import ExpenseForm from "../src/components/ExpenseForm.vue";
import { useCatalogStore } from "../src/stores/catalog.js";
import { useQueueStore, _resetForTest as resetQueueStore } from "../src/stores/queue.js";
import { useCurrencyStore } from "../src/stores/currency.js";
import { useLastSavedStore } from "../src/stores/lastSaved.js";
import { useToastStore } from "../src/stores/toast.js";
import { useCommentsStore } from "../src/stores/comments.js";
import * as flushQueueModule from "../src/composables/flushQueue.js";
import { currencyColor } from "../src/data/currency-colors.js";

beforeEach(async () => {
  await allure.epic("Expenses");
  await allure.feature("Frontend");
  await allure.story("ExpenseForm");
});

const SAMPLE = {
  catalog_version: 1,
  category_groups: [
    { id: 1, name: "еда", is_active: true },
    { id: 2, name: "транспорт", is_active: true },
  ],
  categories: [
    { id: 10, group_id: 1, name: "еда", is_active: true },
    { id: 11, group_id: 1, name: "кафе", is_active: true },
    { id: 12, group_id: 2, name: "такси", is_active: true },
    { id: 13, group_id: 2, name: "метро", is_active: true },
  ],
  events: [
    {
      id: 100,
      name: "trip",
      date_from: "2026-04-01",
      date_to: "2026-12-31",
      auto_attach_enabled: false,
      is_active: true,
    },
    {
      id: 101,
      name: "old-conference",
      date_from: "2025-01-01",
      date_to: "2025-12-31",
      auto_attach_enabled: false,
      is_active: false,
    },
  ],
  tags: [
    { id: 200, name: "vacation", is_active: true },
    { id: 201, name: "work", is_active: true },
  ],
};

async function resetQueueDb() {
  await resetQueueStore();
  await new Promise((resolve) => {
    const del = indexedDB.deleteDatabase("dinary-v2");
    del.onsuccess = del.onerror = del.onblocked = () => resolve();
    setTimeout(resolve, 1000);
  });
}

let pinia;

enableAutoUnmount(afterEach);

beforeEach(async () => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date(2026, 11, 15, 12) });
  localStorage.clear();
  await resetQueueDb();
  // After the awaits: a store action left over from an earlier test re-activates its own pinia.
  pinia = createPinia();
  setActivePinia(pinia);
  vi.spyOn(flushQueueModule, "flushQueue").mockResolvedValue();
  globalThis.fetch = vi.fn(async (url) => {
    const u = String(url);
    if (u.startsWith("/api/currencies")) {
      return {
        ok: true,
        status: 200,
        json: async () => ({ codes: ["RSD"], default_code: "RSD" }),
      };
    }
    return { ok: false, status: 304, json: async () => ({}) };
  });
});

afterEach(async () => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  await resetQueueDb();
});

function seedCatalog({ defaults = true } = {}) {
  const catalog = useCatalogStore();
  catalog.replaceSnapshot(SAMPLE);
  if (defaults) {
    catalog.applyExpenseDefaults({
      default_group_id: 1,
      default_category_ids: { "1": 10, "2": 12 },
    });
  }
}

function mountForm() {
  return mount(ExpenseForm, {
    global: { plugins: [pinia] },
  });
}

describe("ExpenseForm: defaults and selectors", () => {
  it("shows category name in pick-btn after default category is set", async () => {
    seedCatalog();
    const wrapper = mountForm();
    await flushPromises();
    expect(wrapper.find('[data-testid="category-pick-btn"]').text()).toContain("еда");
  });

  it("shows placeholder in pick-btn when no default category", async () => {
    seedCatalog({ defaults: false });
    const wrapper = mountForm();
    await flushPromises();
    expect(wrapper.find('[data-testid="category-pick-btn"]').text()).toContain("Select category");
  });

  it("category-pick-btn shows category set via CategorySheet select", async () => {
    seedCatalog();
    const wrapper = mountForm();
    await flushPromises();
    await wrapper.find('[data-testid="category-pick-btn"]').trigger("click");
    await flushPromises();
    const sheet = wrapper.findComponent({ name: "CategorySheet" });
    sheet.vm.$emit("select", 11);
    await flushPromises();
    expect(wrapper.find('[data-testid="category-pick-btn"]').text()).toContain("кафе");
  });

  it("category-pick-btn shows the picked category when it crosses into another group", async () => {
    // Default group is 1; picking "метро" (id 13) lives in group 2, whose default
    // category is "такси" (id 12).
    seedCatalog();
    const wrapper = mountForm();
    await flushPromises();
    const sheet = wrapper.findComponent({ name: "CategorySheet" });
    sheet.vm.$emit("select", 13);
    await flushPromises();
    expect(wrapper.find('[data-testid="category-pick-btn"]').text()).toContain("метро");
  });
});

describe("ExpenseForm: a picked category beats the default", () => {
  it("keeps a category picked while the catalog is still loading", async () => {
    seedCatalog();
    useCatalogStore().catalogFetchedAt = null;
    const answer = globalThis.fetch;
    let release;
    const loading = new Promise((resolve) => { release = resolve; });
    globalThis.fetch = vi.fn(async (url) => {
      if (String(url) === "/api/catalog") await loading;
      return answer(url);
    });
    const wrapper = mountForm();
    wrapper.findComponent({ name: "CategorySheet" }).vm.$emit("select", 13);
    await flushPromises();
    release();
    await flushPromises();
    expect(wrapper.find('[data-testid="category-pick-btn"]').text()).toContain("метро");
  });
});

describe("ExpenseForm: quick picks", () => {
  it("offers only visible categories under their current names", async () => {
    seedCatalog();
    useCatalogStore().replaceSnapshot({
      ...SAMPLE,
      categories: SAMPLE.categories.map((c) => {
        if (c.id === 11) return { ...c, is_hidden: true };
        return c.id === 12 ? { ...c, name: "taxi" } : c;
      }),
      frequent_categories: [
        { id: 11, name: "кафе" },
        { id: 12, name: "такси" },
      ],
    });
    const wrapper = mountForm();
    await flushPromises();
    expect(wrapper.findAll(".pick-pill").map((p) => p.text())).toEqual(["taxi"]);
  });
});

describe("ExpenseForm: currency pill color", () => {
  it("fills the pill with the color of the picked currency", async () => {
    globalThis.fetch = vi.fn(async () => ({
      ok: true,
      status: 200,
      json: async () => ({ codes: ["EUR", "RSD"], default_code: "RSD" }),
    }));
    seedCatalog();
    const wrapper = mountForm();
    await flushPromises();
    const pill = wrapper.find('[data-testid="currency-pill"]');
    expect(pill.element.style.background).toBe(currencyColor("RSD"));

    await pill.trigger("click");
    const eurChip = wrapper.findAll(".currency-chip").find((c) => c.text() === "EUR");
    await eurChip.trigger("click");

    expect(pill.text()).toBe("EUR");
    expect(pill.element.style.background).toBe(currencyColor("EUR"));
    wrapper.unmount();
  });
});

describe("ExpenseForm: save flow", () => {
  it("rejects an invalid amount with a toast and does not enqueue", async () => {
    seedCatalog();
    const queue = useQueueStore();
    const wrapper = mountForm();
    await flushPromises();
    await wrapper.vm.save();
    await flushPromises();
    expect(queue.items).toHaveLength(0);
  });

  it("enqueues a valid expense", async () => {
    seedCatalog();
    const queue = useQueueStore();
    const wrapper = mountForm();
    await flushPromises();
    await wrapper.find("[data-testid='amount-input']").setValue("123.45");
    await wrapper.find("#date").setValue("2026-05-04");
    await wrapper.vm.save();
    await flushPromises();
    expect(queue.items).toHaveLength(1);
    expect(queue.items[0]).toMatchObject({
      amount: 123.45,
      currency: "RSD",
      category_id: 10,
    });
    expect(queue.items[0].expense_datetime).toMatch(/^2026-05-04T/);
  });

  it("asks for another category when the selected one was hidden before saving", async () => {
    seedCatalog();
    const queue = useQueueStore();
    const toast = vi.spyOn(useToastStore(), "show");
    const wrapper = mountForm();
    await flushPromises();
    wrapper.findComponent({ name: "CategorySheet" }).vm.$emit("select", 11);
    await wrapper.find("[data-testid='amount-input']").setValue("5");

    useCatalogStore().replaceSnapshot({
      ...SAMPLE,
      categories: SAMPLE.categories.map((c) => (c.id === 11 ? { ...c, is_hidden: true } : c)),
    });
    await wrapper.vm.save();
    await flushPromises();

    expect(queue.items).toHaveLength(0);
    expect(toast).toHaveBeenCalledWith('"кафе" is hidden now. Select another category', "error");
    expect(wrapper.find('[data-testid="category-pick-btn"]').text()).toContain("Select category");
    expect(wrapper.find("[data-testid='amount-input']").element.value).toBe("5");

    wrapper.findComponent({ name: "CategorySheet" }).vm.$emit("select", 10);
    await wrapper.vm.save();
    await flushPromises();
    expect(queue.items).toHaveLength(1);
    expect(queue.items[0]).toMatchObject({ amount: 5, category_id: 10 });
  });

  it("refuses a cleared date, keeps the draft and saves it once a date is set", async () => {
    seedCatalog();
    const queue = useQueueStore();
    const toast = vi.spyOn(useToastStore(), "show");
    const wrapper = mountForm();
    await flushPromises();
    await wrapper.find("[data-testid='amount-input']").setValue("5");
    await wrapper.find("#comment").setValue("lunch");
    await wrapper.find("#date").setValue("");
    await wrapper.vm.save();
    await flushPromises();

    expect(await queue.refresh()).toHaveLength(0);
    expect(toast).toHaveBeenCalledWith("Enter a valid date", "error");
    expect(wrapper.find("[data-testid='amount-input']").element.value).toBe("5");
    expect(wrapper.find("#comment").element.value).toBe("lunch");

    await wrapper.find("#date").setValue("2026-05-04");
    await wrapper.vm.save();
    await flushPromises();
    expect(queue.items).toHaveLength(1);
    expect(queue.items[0]).toMatchObject({ amount: 5, comment: "lunch" });
    expect(queue.items[0].expense_datetime).toMatch(/^2026-05-04T/);
  });

  it("adds the saved comment to the suggestions under its category", async () => {
    seedCatalog();
    const comments = useCommentsStore();
    const wrapper = mountForm();
    await flushPromises();
    await wrapper.find("[data-testid='amount-input']").setValue("5");
    await wrapper.find("#date").setValue("2026-05-04");
    await wrapper.find("#comment").setValue("  Weekly  market ");
    await wrapper.vm.save();
    await flushPromises();
    expect(comments.entries).toHaveLength(1);
    expect(comments.entries[0]).toMatchObject({ text: "Weekly market", uses: 1, last_used: "2026-05-04" });
    expect(Object.keys(comments.entries[0].categories)).toEqual(["10"]);
  });

  it("suggests past comments of the selected category first", async () => {
    seedCatalog();
    const comments = useCommentsStore();
    comments.entries = [
      { text: "elsewhere", score: 9, uses: 9, last_used: "2026-05-01", categories: { 12: 9 } },
      { text: "here", score: 1, uses: 1, last_used: "2026-05-01", categories: { 10: 1 } },
    ];
    const wrapper = mountForm();
    await flushPromises();
    await wrapper.find("#comment").trigger("focus");
    const options = wrapper.findAll('[data-testid="comment-option"]').map((o) => o.text());
    expect(options).toEqual(["here", "elsewhere"]);
  });

  it("uses the currency store's selected code in the enqueued payload", async () => {
    seedCatalog();
    const queue = useQueueStore();
    const currency = useCurrencyStore();
    globalThis.fetch = vi.fn(async (url) => {
      const u = String(url);
      if (u.startsWith("/api/currencies")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            codes: ["RSD", "EUR"],
            default_code: "RSD",
          }),
        };
      }
      return { ok: false, status: 304, json: async () => ({}) };
    });
    currency.setLastUsed("EUR");
    const wrapper = mountForm();
    await flushPromises();
    await wrapper.find("[data-testid='amount-input']").setValue("10");
    await wrapper.vm.save();
    await flushPromises();
    expect(queue.items[0].currency).toBe("EUR");
  });
});

describe("ExpenseForm: left open past midnight in Belgrade", () => {
  beforeEach(() => {
    vi.stubEnv("TZ", "Europe/Belgrade");
    vi.setSystemTime(new Date("2026-12-15T22:50:00Z"));
  });

  afterEach(() => vi.unstubAllEnvs());

  it.each([
    ["the app is shown again", () => document.dispatchEvent(new Event("visibilitychange"))],
    ["the window gets the focus", () => window.dispatchEvent(new Event("focus"))],
  ])("shows the new day when %s", async (_name, comeBack) => {
    seedCatalog();
    const wrapper = mountForm();
    await flushPromises();
    vi.setSystemTime(new Date("2026-12-15T23:10:00Z"));
    comeBack();
    await flushPromises();
    expect(wrapper.find("#date").element.value).toBe("2026-12-16");
  });

  it("queues the expense on the new day when saved without leaving", async () => {
    seedCatalog();
    const wrapper = mountForm();
    await flushPromises();
    await wrapper.find("[data-testid='amount-input']").setValue("5");
    vi.setSystemTime(new Date("2026-12-15T23:10:00Z"));
    await wrapper.vm.save();
    expect(useQueueStore().items[0].expense_datetime).toBe("2026-12-16T00:10:00+01:00");
  });
});

describe("ExpenseForm: repeated taps on Save", () => {
  async function mountWithAmount(amount) {
    seedCatalog();
    const wrapper = mountForm();
    await flushPromises();
    await wrapper.find("[data-testid='amount-input']").setValue(amount);
    return wrapper;
  }

  const amountInput = (wrapper) => wrapper.find("[data-testid='amount-input']");
  const savedAmounts = async () => (await useQueueStore().refresh()).map((item) => item.amount);

  it("queues one expense for taps before the form resets, and a later one separately", async () => {
    const toast = vi.spyOn(useToastStore(), "show");
    const wrapper = await mountWithAmount("5");
    await Promise.all([wrapper.vm.save(), wrapper.vm.save()]);
    await wrapper.vm.save();
    expect(await savedAmounts()).toEqual([5]);

    await vi.waitFor(() => expect(amountInput(wrapper).element.value).toBe(""), { timeout: 3000 });
    expect(toast.mock.calls).toEqual([["5 RSD", "success"]]);

    await amountInput(wrapper).setValue("7");
    await wrapper.vm.save();
    expect(await savedAmounts()).toEqual([5, 7]);
  });

  it("can be saved again at once after a failed save", async () => {
    const wrapper = await mountWithAmount("5");
    vi.spyOn(useQueueStore(), "enqueue").mockRejectedValueOnce(new Error("disk full"));
    await wrapper.vm.save();
    expect(await savedAmounts()).toEqual([]);
    expect(amountInput(wrapper).element.value).toBe("5");

    await wrapper.vm.save();
    expect(await savedAmounts()).toEqual([5]);
  });

  it("queues one expense, shown as pending, when the list cannot be read back", async () => {
    const toast = vi.spyOn(useToastStore(), "show");
    const wrapper = await mountWithAmount("5");
    vi.spyOn(IDBObjectStore.prototype, "getAll").mockImplementationOnce(() => {
      throw new DOMException("read failed", "DataError");
    });
    await wrapper.vm.save();
    await wrapper.vm.save();
    expect(useLastSavedStore().expense).toMatchObject({ amount: 5, synced: false });
    await vi.waitFor(() => expect(amountInput(wrapper).element.value).toBe(""), { timeout: 3000 });
    expect(toast.mock.calls).toEqual([["5 RSD", "success"]]);
    expect(await savedAmounts()).toEqual([5]);
  });

  it("can be saved at once after a rejected amount", async () => {
    const wrapper = await mountWithAmount("0");
    await wrapper.vm.save();
    await amountInput(wrapper).setValue("5");
    await wrapper.vm.save();
    expect(await savedAmounts()).toEqual([5]);
  });
});

describe("ExpenseForm: + New buttons open inline create rows", () => {
  it("opens inline event form when the event + New button is clicked", async () => {
    seedCatalog();
    const wrapper = mountForm();
    await flushPromises();
    await wrapper.find('[aria-label="New event"]').trigger("click");
    await flushPromises();
    expect(wrapper.find('[data-testid="inline-create-event"]').exists()).toBe(true);
  });

  it("opens inline create row when the + New tag button is clicked", async () => {
    seedCatalog();
    const wrapper = mountForm();
    await flushPromises();
    await wrapper.find('[aria-label="New tag"]').trigger("click");
    await flushPromises();
    expect(wrapper.find('[data-testid="inline-create-row"]').exists()).toBe(true);
  });

  it("category-pick-btn sets categorySheetOpen to true when clicked", async () => {
    seedCatalog();
    const wrapper = mountForm();
    await flushPromises();
    const btn = wrapper.find('[data-testid="category-pick-btn"]');
    expect(btn.exists()).toBe(true);
    await btn.trigger("click");
    await flushPromises();
    const sheet = wrapper.findComponent({ name: "CategorySheet" });
    expect(sheet.props("open")).toBe(true);
  });
});

describe("ExpenseForm: receipt-parsed event is ignored", () => {
  it("does not change amount or date when dinary:receipt-parsed is dispatched", async () => {
    seedCatalog();
    const wrapper = mountForm();
    await flushPromises();

    window.dispatchEvent(
      new CustomEvent("dinary:receipt-parsed", {
        detail: { amount: 999, date: "2099-01-01" },
      }),
    );
    await flushPromises();

    expect(wrapper.find("[data-testid='amount-input']").element.value).toBe("");
    // Date should not have been overwritten with the event's date
    expect(wrapper.find("#date").element.value).not.toBe("2099-01-01");
  });
});

describe("ExpenseForm: offline init", () => {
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

  it("skips catalog and currency fetches when offline", async () => {
    const restore = mockOnLine(false);
    try {
      const fetchSpy = vi.fn();
      globalThis.fetch = fetchSpy;
      const wrapper = mountForm();
      await flushPromises();
      expect(fetchSpy).not.toHaveBeenCalled();
      wrapper.unmount();
    } finally {
      restore();
    }
  });

  it("sets selectedCurrency from preferredCode when offline", async () => {
    const restore = mockOnLine(false);
    try {
      localStorage.setItem("dinary.currency.lastUsed", "EUR");
      const currency = useCurrencyStore();
      currency.codes = ["EUR", "RSD"];
      const wrapper = mountForm();
      await flushPromises();
      expect(wrapper.find('[data-testid="currency-pill"]').text()).toContain("EUR");
      wrapper.unmount();
    } finally {
      restore();
    }
  });

  it("shows no error toast when offline", async () => {
    const restore = mockOnLine(false);
    try {
      const { useToastStore } = await import("../src/stores/toast.js");
      const toast = useToastStore();
      const showSpy = vi.spyOn(toast, "show");
      const wrapper = mountForm();
      await flushPromises();
      const errorCalls = showSpy.mock.calls.filter(([, type]) => type === "error");
      expect(errorCalls).toHaveLength(0);
      wrapper.unmount();
    } finally {
      restore();
    }
  });
});

describe("ExpenseForm: event chip reactivity after catalog changes", () => {
  it("inactive event is not shown as chip", async () => {
    seedCatalog();
    const wrapper = mountForm();
    await flushPromises();
    expect(wrapper.find('[data-testid="event-chip-101"]').exists()).toBe(false);
  });

  it("reactivated event (outside ±30d window) appears as chip without page reload", async () => {
    seedCatalog();
    const catalog = useCatalogStore();
    const wrapper = mountForm();
    await flushPromises();
    expect(wrapper.find('[data-testid="event-chip-101"]').exists()).toBe(false);

    catalog.replaceSnapshot({
      ...SAMPLE,
      events: [
        SAMPLE.events.find((e) => e.id === 100),
        { id: 101, name: "old-conference", date_from: "2025-01-01", date_to: "2025-12-31", auto_attach_enabled: false, is_active: true },
      ],
    });
    await flushPromises();

    expect(wrapper.find('[data-testid="event-chip-101"]').exists()).toBe(true);
  });

  it("deactivated event disappears from chips without page reload", async () => {
    seedCatalog();
    const catalog = useCatalogStore();
    const wrapper = mountForm();
    await flushPromises();
    expect(wrapper.find('[data-testid="event-chip-100"]').exists()).toBe(true);

    catalog.replaceSnapshot({
      ...SAMPLE,
      events: [
        { id: 100, name: "trip", date_from: "2026-04-01", date_to: "2026-12-31", auto_attach_enabled: false, is_active: false },
        SAMPLE.events.find((e) => e.id === 101),
      ],
    });
    await flushPromises();

    expect(wrapper.find('[data-testid="event-chip-100"]').exists()).toBe(false);
  });
});

describe("ExpenseForm: event and tag manage panels", () => {
  it("the event cog toggles a panel with active and hidden events and their dates", async () => {
    seedCatalog();
    const wrapper = mountForm();
    await flushPromises();
    expect(wrapper.find('[data-testid="manage-list"]').exists()).toBe(false);

    await wrapper.find('[aria-label="Manage events"]').trigger("click");

    const names = wrapper.findAll('[data-testid="manage-list"] .inactive-name').map((n) => n.text());
    expect(names).toEqual([
      "trip (2026-04-01..2026-12-31)",
      "old-conference (2025-01-01..2025-12-31)",
    ]);

    await wrapper.find('[aria-label="Close events"]').trigger("click");
    expect(wrapper.find('[data-testid="manage-list"]').exists()).toBe(false);
  });

  it("panel buttons hide, restore and edit the tapped event", async () => {
    seedCatalog();
    const catalog = useCatalogStore();
    const deactivate = vi.spyOn(catalog, "deactivate").mockResolvedValue({});
    const reactivate = vi.spyOn(catalog, "reactivate").mockResolvedValue({});
    const wrapper = mountForm();
    await flushPromises();
    await wrapper.find('[aria-label="Manage events"]').trigger("click");

    await wrapper.find(".inactive-hide").trigger("click");
    await flushPromises();
    await wrapper.find(".inactive-activate").trigger("click");
    await flushPromises();
    await wrapper.find(".inactive-edit").trigger("click");

    expect(deactivate).toHaveBeenCalledWith("event", 100);
    expect(reactivate).toHaveBeenCalledWith("event", 101);
    expect(wrapper.findComponent({ name: "EditModal" }).props()).toMatchObject({
      open: true,
      kind: "event",
      item: { id: 100 },
    });
    wrapper.unmount();
  });

  it("the tag cog opens a panel that hides the tapped tag", async () => {
    seedCatalog();
    const deactivate = vi.spyOn(useCatalogStore(), "deactivate").mockResolvedValue({});
    const wrapper = mountForm();
    await flushPromises();
    await wrapper.find('[aria-label="Manage tags"]').trigger("click");

    await wrapper.find(".inactive-hide").trigger("click");
    await flushPromises();

    expect(deactivate).toHaveBeenCalledWith("tag", 200);
  });
});

describe("ExpenseForm: category-row manage gear", () => {
  const TELEPORT_STUB = { props: ["to"], template: "<div><slot /></div>" };

  function mountFormWithTeleportStub() {
    return mount(ExpenseForm, {
      global: { plugins: [pinia], stubs: { Teleport: TELEPORT_STUB } },
    });
  }

  it("gear opens the category sheet directly into manage mode", async () => {
    seedCatalog();
    const wrapper = mountFormWithTeleportStub();
    await flushPromises();

    await wrapper.find('[data-testid="category-manage-btn"]').trigger("click");
    await flushPromises();

    const sheet = wrapper.findComponent({ name: "CategorySheet" });
    expect(sheet.props("open")).toBe(true);
    expect(wrapper.find('[data-testid="manage-view"]').exists()).toBe(true);
  });

  it("normal row click opens the sheet without entering manage mode", async () => {
    seedCatalog();
    const wrapper = mountFormWithTeleportStub();
    await flushPromises();

    await wrapper.find('[data-testid="category-pick-btn"]').trigger("click");
    await flushPromises();

    const sheet = wrapper.findComponent({ name: "CategorySheet" });
    expect(sheet.props("open")).toBe(true);
    expect(wrapper.find('[data-testid="manage-view"]').exists()).toBe(false);
  });

  it("does not carry manage mode over to a later normal-click reopen", async () => {
    seedCatalog();
    const wrapper = mountFormWithTeleportStub();
    await flushPromises();

    await wrapper.find('[data-testid="category-manage-btn"]').trigger("click");
    await flushPromises();
    expect(wrapper.find('[data-testid="manage-view"]').exists()).toBe(true);

    const sheet = wrapper.findComponent({ name: "CategorySheet" });
    sheet.vm.$emit("close");
    await flushPromises();

    await wrapper.find('[data-testid="category-pick-btn"]').trigger("click");
    await flushPromises();
    expect(wrapper.findComponent({ name: "CategorySheet" }).props("open")).toBe(true);
    expect(wrapper.find('[data-testid="manage-view"]').exists()).toBe(false);
  });
});
