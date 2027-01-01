import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { mount, flushPromises, enableAutoUnmount } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import ReceiptQueuePanel from "../src/components/ReceiptQueuePanel.vue";
import { useReviewStore } from "../src/stores/review.js";
import { useToastStore } from "../src/stores/toast.js";

beforeEach(async () => {
  await allure.epic("Review & Rules");
  await allure.feature("Frontend");
  await allure.story("ReceiptQueuePanel");
});

enableAutoUnmount(afterEach);

const EMPTY_QUEUE = { pending: 0, in_progress: 0, sleeping: 0, poisoned: 0 };

const STUCK = {
  receipt_id: 1,
  status: "poisoned",
  retry_count: 4,
  last_error: "boom",
  created_at: "2026-06-01 10:00:00",
  store_name_raw: "Maxi",
  amount: 123.45,
  currency: "RSD",
};

const UNDECODED = {
  ...STUCK,
  receipt_id: 2,
  status: "pending",
  retry_count: 0,
  last_error: null,
  store_name_raw: "",
  amount: null,
  currency: null,
};

const CategorySheetStub = {
  name: "CategorySheet",
  props: ["open", "title"],
  emits: ["select", "close"],
  template: '<div v-if="open" data-testid="category-sheet-stub" />',
};

let pinia;
let review;

beforeEach(() => {
  localStorage.clear();
  pinia = createPinia();
  setActivePinia(pinia);
  review = useReviewStore();
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

function mountPanel({ queue = EMPTY_QUEUE, stuck = [] } = {}) {
  review.receiptsQueue = queue;
  review.stuckReceipts = stuck;
  return mount(ReceiptQueuePanel, {
    global: { plugins: [pinia], stubs: { CategorySheet: CategorySheetStub } },
  });
}

describe("ReceiptQueuePanel: queue counts", () => {
  it("shows a chip for every non-empty bucket", () => {
    const wrapper = mountPanel({ queue: { pending: 2, in_progress: 0, sleeping: 3, poisoned: 1 } });
    const chips = wrapper.findAll('[data-testid="queue-section"] .queue-chip').map((c) => c.text());
    expect(chips).toEqual(["2 queued", "3 sleeping", "1 failed"]);
  });

  it("shows nothing when the queue is empty and no receipt is stuck", () => {
    const wrapper = mountPanel();
    expect(wrapper.find('[data-testid="queue-section"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="stuck-section"]').exists()).toBe(false);
  });
});

describe("ReceiptQueuePanel: stuck receipts", () => {
  it("shows the decoded amount, state, age and reason with an enabled action", () => {
    vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-06-01T13:30:00Z") });
    const wrapper = mountPanel({ stuck: [STUCK] });
    const text = wrapper.find('[data-testid="stuck-row"]').text();
    for (const part of ["Maxi", "123.45", "failed", "4 retries", "3h ago", "boom"]) {
      expect(text).toContain(part);
    }
    expect(wrapper.find('[data-testid="stuck-resolve-btn"]').attributes("disabled")).toBeUndefined();
  });

  it("shows placeholders and a disabled action when the receipt could not be decoded", () => {
    const wrapper = mountPanel({ stuck: [UNDECODED] });
    const row = wrapper.find('[data-testid="stuck-row"]');
    expect(row.text()).toContain("Store name: —");
    expect(row.text()).toContain("amount unknown");
    expect(row.find(".stuck-reason").exists()).toBe(false);
    expect(row.find('[data-testid="stuck-resolve-btn"]').attributes("disabled")).toBeDefined();
  });

  it("saves the receipt as an expense in the picked category", async () => {
    const resolve = vi.spyOn(review, "resolveStuckReceipt").mockResolvedValue();
    const wrapper = mountPanel({ stuck: [UNDECODED, STUCK] });
    await wrapper.findAll('[data-testid="stuck-resolve-btn"]')[1].trigger("click");
    expect(wrapper.find('[data-testid="category-sheet-stub"]').exists()).toBe(true);

    wrapper.findComponent(CategorySheetStub).vm.$emit("select", 5);
    await flushPromises();

    expect(resolve).toHaveBeenCalledWith(1, { categoryId: 5 });
  });

  it("shows why the receipt could not be saved", async () => {
    vi.spyOn(review, "resolveStuckReceipt").mockRejectedValue(new Error("already done"));
    const wrapper = mountPanel({ stuck: [STUCK] });
    await wrapper.find('[data-testid="stuck-resolve-btn"]').trigger("click");
    wrapper.findComponent(CategorySheetStub).vm.$emit("select", 5);
    await flushPromises();
    expect(useToastStore()).toMatchObject({ message: "already done", type: "error" });
  });

  it("does not open the category picker offline", async () => {
    const wrapper = mountPanel({ stuck: [STUCK] });
    window.dispatchEvent(new Event("offline"));
    await wrapper.find('[data-testid="stuck-resolve-btn"]').trigger("click");
    expect(wrapper.find('[data-testid="category-sheet-stub"]').exists()).toBe(false);
    expect(useToastStore().message).toBe("Not available offline");
  });
});
