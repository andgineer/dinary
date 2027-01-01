import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import QueueModal from "../src/components/QueueModal.vue";
import { useCatalogStore } from "../src/stores/catalog.js";
import { useLastSavedStore } from "../src/stores/lastSaved.js";
import { useQueueStore, _resetForTest as resetQueueStore } from "../src/stores/queue.js";
import { useToastStore } from "../src/stores/toast.js";
import * as flushQueueModule from "../src/composables/flushQueue.js";

beforeEach(async () => {
  await allure.epic("Expenses");
  await allure.feature("Frontend");
  await allure.story("Rejected queued expense");
});

enableAutoUnmount(afterEach);

const REJECTED = {
  client_expense_id: "client-1",
  amount: 12.5,
  currency: "EUR",
  category_id: 10,
  category_name: "food",
  event_id: null,
  tag_ids: [200],
  comment: "lunch",
  expense_datetime: "2026-05-04T08:15:00+02:00",
  send_error: "Hidden category_id: 10",
};

const CATALOG = {
  catalog_version: 1,
  category_groups: [{ id: 1, name: "food", is_active: true }],
  categories: [
    { id: 10, group_id: 1, name: "food", is_active: true, is_hidden: true },
    { id: 11, group_id: 1, name: "cafe", is_active: true },
  ],
  events: [],
  tags: [{ id: 200, name: "dog", is_active: true }],
};

async function resetQueueDb() {
  await resetQueueStore();
  await new Promise((resolve) => {
    const del = indexedDB.deleteDatabase("dinary-v2");
    del.onsuccess = del.onerror = del.onblocked = resolve;
  });
}

let pinia;
let queue;
let flush;
let toast;

beforeEach(async () => {
  localStorage.clear();
  await resetQueueDb();
  pinia = createPinia();
  setActivePinia(pinia);
  flush = vi.spyOn(flushQueueModule, "flushQueue").mockResolvedValue();
  toast = vi.spyOn(useToastStore(), "show");
  globalThis.fetch = vi.fn(async () => ({
    ok: true,
    status: 200,
    headers: new Headers(),
    json: async () => ({ version: "test", codes: ["RSD", "EUR"], default_code: "RSD" }),
  }));
  useCatalogStore().replaceSnapshot(CATALOG);
  vi.spyOn(useCatalogStore(), "loadIfNeeded").mockResolvedValue();
  queue = useQueueStore();
});

afterEach(async () => {
  vi.restoreAllMocks();
  await resetQueueDb();
});

async function openQueue(...entries) {
  for (const entry of entries) await queue.enqueue(entry);
  const wrapper = mount(QueueModal, {
    props: { open: true },
    global: { plugins: [pinia], stubs: { teleport: true, transition: true } },
  });
  await vi.waitFor(() =>
    expect(wrapper.findAll('[data-testid="queue-item"]')).toHaveLength(queue.items.length),
  );
  return wrapper;
}

const byId = (wrapper, id) => wrapper.find(`[data-testid="${id}"]`);

async function openEdit(...entries) {
  const wrapper = await openQueue(...entries);
  await byId(wrapper, "queue-edit").trigger("click");
  await flushPromises();
  return wrapper;
}

async function pickCafeAndSave(wrapper) {
  wrapper.findComponent({ name: "CategorySheet" }).vm.$emit("select", 11);
  await byId(wrapper, "queued-save").trigger("click");
  await vi.waitFor(() => expect(byId(wrapper, "queued-expense-sheet").exists()).toBe(false));
}

describe("a rejected entry in the queue window", () => {
  it("is the only kind that can be edited or removed", async () => {
    const wrapper = await openQueue(REJECTED, { ...REJECTED, client_expense_id: "client-2", send_error: undefined });
    const [rejected, waiting] = wrapper.findAll('[data-testid="queue-item"]');
    expect(rejected.findAll("button").map((b) => b.text())).toEqual(["Edit", "Remove"]);
    expect(waiting.findAll("button")).toHaveLength(0);
  });

  it("opens in the entry form with its values and the reason", async () => {
    const wrapper = await openEdit(REJECTED);
    const sheet = byId(wrapper, "queued-expense-sheet");
    expect(sheet.find('[data-testid="rejection-reason"]').text()).toContain("Hidden category_id: 10");
    expect(sheet.find('[data-testid="amount-input"]').element.value).toBe("12.5");
    expect(sheet.find('[data-testid="currency-pill"]').text()).toBe("EUR");
    expect(sheet.find("#queued-date").element.value).toBe("2026-05-04");
    expect(sheet.find("#queued-comment").element.value).toBe("lunch");
    expect(sheet.find('input[name="tag"]').element.checked).toBe(true);
  });

  it("opens an entry without a currency in RSD, as it would be sent", async () => {
    localStorage.setItem("dinary.currency.lastUsed", "EUR");
    const wrapper = await openEdit({ ...REJECTED, currency: undefined });
    await flushPromises();
    expect(byId(wrapper, "currency-pill").text()).toBe("RSD");
  });

  it("is replaced under its own ids and sent again on save", async () => {
    const wrapper = await openEdit(REJECTED);
    const { id } = queue.items[0];
    await pickCafeAndSave(wrapper);
    expect(queue.items).toHaveLength(1);
    expect(queue.items[0]).toMatchObject({
      ...REJECTED,
      id,
      category_id: 11,
      category_name: "cafe",
      send_error: undefined,
    });
    expect(flush).toHaveBeenCalledWith({ again: true });
    expect(wrapper.find('[data-testid="queue-edit"]').exists()).toBe(false);
  });

  it("is replaced once when Save is tapped twice", async () => {
    const wrapper = await openEdit(REJECTED);
    const correct = vi.spyOn(queue, "correct");
    const form = wrapper.findComponent({ name: "ExpenseForm" });
    wrapper.findComponent({ name: "CategorySheet" }).vm.$emit("select", 11);
    await Promise.all([form.vm.save(), form.vm.save()]);
    expect(correct).toHaveBeenCalledTimes(1);
    expect(form.emitted("corrected")).toHaveLength(1);
  });

  it("stays as it was when its hidden category is kept or the edit is cancelled", async () => {
    const wrapper = await openEdit(REJECTED);
    const before = { ...queue.items[0] };
    await byId(wrapper, "queued-save").trigger("click");
    expect(toast).toHaveBeenCalledWith('"food" is hidden now. Select another category', "error");
    await wrapper.find('[data-testid="amount-input"]').setValue("99");
    await byId(wrapper, "queued-cancel").trigger("click");
    expect(byId(wrapper, "queued-expense-sheet").exists()).toBe(false);
    expect(byId(wrapper, "queue-item").exists()).toBe(true);
    expect(await queue.refresh()).toEqual([before]);
    expect(flush).not.toHaveBeenCalled();
  });

  it("stays as it was, with the sheet open, until a cleared date is set again", async () => {
    const wrapper = await openEdit(REJECTED);
    const before = { ...queue.items[0] };
    wrapper.findComponent({ name: "CategorySheet" }).vm.$emit("select", 11);
    await wrapper.find("#queued-date").setValue("");
    await byId(wrapper, "queued-save").trigger("click");
    await flushPromises();
    expect(toast).toHaveBeenCalledWith("Enter a valid date", "error");
    expect(byId(wrapper, "queued-expense-sheet").exists()).toBe(true);
    expect(await queue.refresh()).toEqual([before]);

    await wrapper.find("#queued-date").setValue("2026-05-05");
    await pickCafeAndSave(wrapper);
    expect(queue.items[0].expense_datetime).toMatch(/^2026-05-05T/);
  });

  it("updates the last saved card only when the card shows it", async () => {
    const lastSaved = useLastSavedStore();
    lastSaved.record(REJECTED, { synced: false });
    await pickCafeAndSave(await openEdit(REJECTED));
    expect(lastSaved.expense).toMatchObject({ client_expense_id: "client-1", category_name: "cafe", synced: false });

    lastSaved.record({ ...REJECTED, client_expense_id: "later" }, { synced: true });
    await queue.update(queue.items[0].id, { send_error: "again" });
    await pickCafeAndSave(await openEdit());
    expect(lastSaved.expense.client_expense_id).toBe("later");
  });

  it("is not queued again when it was sent while being edited", async () => {
    const wrapper = await openEdit(REJECTED);
    await queue.remove(queue.items[0].id);
    await pickCafeAndSave(wrapper);
    expect(toast).toHaveBeenCalledWith("This expense has already been sent", "info");
    expect(await queue.refresh()).toEqual([]);
  });

  it("is removed only after the confirmation", async () => {
    useLastSavedStore().record(REJECTED, { synced: false });
    const wrapper = await openQueue(REJECTED);
    await byId(wrapper, "queue-remove").trigger("click");
    expect(byId(wrapper, "confirm-delete-sheet").text()).toContain("12.5 EUR");
    await byId(wrapper, "confirm-cancel").trigger("click");
    expect(byId(wrapper, "confirm-delete-sheet").exists()).toBe(false);
    expect(await queue.count()).toBe(1);

    await byId(wrapper, "queue-remove").trigger("click");
    await byId(wrapper, "confirm-delete").trigger("click");
    await vi.waitFor(() => expect(byId(wrapper, "confirm-delete-sheet").exists()).toBe(false));
    expect(await queue.count()).toBe(0);
    expect(useLastSavedStore().expense).toBeNull();
  });

  it("closes the confirmation, not the window, on a tap outside", async () => {
    const wrapper = await openQueue(REJECTED);
    await byId(wrapper, "queue-remove").trigger("click");
    await wrapper.find(".modal").trigger("click");
    expect(byId(wrapper, "confirm-delete-sheet").exists()).toBe(false);
    expect(wrapper.emitted("close")).toBeUndefined();
  });

  it("says so when it was sent before the removal", async () => {
    const wrapper = await openQueue(REJECTED);
    await byId(wrapper, "queue-remove").trigger("click");
    await queue.remove(queue.items[0].id);
    await byId(wrapper, "confirm-delete").trigger("click");
    await vi.waitFor(() =>
      expect(toast).toHaveBeenCalledWith("This expense has already been sent", "info"),
    );
  });
});
