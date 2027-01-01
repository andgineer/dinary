import { describe, it, expect, beforeEach, vi, afterEach } from "vitest";
import { nextTick } from "vue";
import { mount, flushPromises } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import ExpenseEditSheet from "../src/components/ExpenseEditSheet.vue";
import { useCatalogStore } from "../src/stores/catalog.js";
import { useReviewStore } from "../src/stores/review.js";
import { useCommentsStore } from "../src/stores/comments.js";
import { useToastStore } from "../src/stores/toast.js";
import * as expenseCorrections from "../src/api/expenseCorrections.js";
import * as recurringApi from "../src/api/recurring.js";
import * as reviewApi from "../src/api/review.js";
import { makePrefill } from "./_recurringFixtures.js";

beforeEach(async () => {
  await allure.epic("Expenses");
  await allure.feature("Frontend");
  await allure.story("ExpenseEditSheet");
});

const TELEPORT_STUB = { props: ["to"], template: "<div><slot /></div>" };

const CATALOG = {
  catalog_version: 1,
  category_groups: [{ id: 1, name: "Food", is_active: true }],
  categories: [
    { id: 10, group_id: 1, name: "groceries", is_active: true },
    { id: 11, group_id: 1, name: "cafe", is_active: true },
  ],
  events: [
    {
      id: 5,
      name: "Trip",
      date_from: "2026-01-01",
      date_to: "2026-12-31",
      auto_attach_enabled: false,
      is_active: true,
      auto_tags: [99],
    },
    {
      id: 6,
      name: "OldEvent",
      date_from: "2025-01-01",
      date_to: "2025-12-31",
      auto_attach_enabled: false,
      is_active: false,
      auto_tags: [],
    },
  ],
  tags: [
    { id: 1, name: "food", is_active: true },
    { id: 2, name: "health", is_active: true },
    { id: 3, name: "archived", is_active: false },
  ],
};

const EXPENSE = {
  id: 42,
  category_id: 10,
  tags: [{ id: 1, name: "food" }],
  event_id: null,
  receipt_id: null,
  has_rule: false,
  amount_original: 100,
  currency_original: "RSD",
};

function mountSheet(props = {}) {
  const pinia = createPinia();
  setActivePinia(pinia);
  useCatalogStore(pinia).replaceSnapshot(CATALOG);
  return {
    pinia,
    wrapper: mount(ExpenseEditSheet, {
      props: { open: true, expense: EXPENSE, suggestions: [], ...props },
      global: { plugins: [pinia], stubs: { Teleport: TELEPORT_STUB, CategorySheet: true } },
    }),
  };
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date(2026, 11, 15, 12) });
  localStorage.clear();
  vi.spyOn(reviewApi, "getReviewFeed").mockReturnValue(new Promise(() => {}));
  vi.spyOn(reviewApi, "getExpensesFeed").mockReturnValue(new Promise(() => {}));
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("ExpenseEditSheet — pre-fill", () => {
  it("pre-fills category from expense.category_id", () => {
    const { wrapper } = mountSheet();
    const chip = wrapper.find('[data-testid="category-chip"]');
    expect(chip.text()).toContain("groceries");
  });

  it("pre-fills active tags from expense.tags", () => {
    const { wrapper } = mountSheet();
    const tagToggle = wrapper.find('[data-testid="tag-toggle-1"]');
    expect(tagToggle.classes()).toContain("is-on");
    const tagToggle2 = wrapper.find('[data-testid="tag-toggle-2"]');
    expect(tagToggle2.classes()).not.toContain("is-on");
  });

  it("pre-fills comment from expense.comment", () => {
    const { wrapper } = mountSheet({ expense: { ...EXPENSE, comment: "business trip" } });
    const input = wrapper.find('[data-testid="comment-input"]');
    expect(input.element.value).toBe("business trip");
  });

  it("leaves comment empty when expense.comment is absent", () => {
    const { wrapper } = mountSheet();
    const input = wrapper.find('[data-testid="comment-input"]');
    expect(input.element.value).toBe("");
  });
});

describe("ExpenseEditSheet — tag toggle", () => {
  it("toggles tag on when clicked off", async () => {
    const { wrapper } = mountSheet();
    const toggle = wrapper.find('[data-testid="tag-toggle-2"]');
    expect(toggle.classes()).not.toContain("is-on");
    await toggle.trigger("click");
    expect(toggle.classes()).toContain("is-on");
  });

  it("removes tag when clicked on", async () => {
    const { wrapper } = mountSheet();
    const toggle = wrapper.find('[data-testid="tag-toggle-1"]');
    expect(toggle.classes()).toContain("is-on");
    await toggle.trigger("click");
    expect(toggle.classes()).not.toContain("is-on");
  });
});

describe("ExpenseEditSheet — event selection merges auto_tags", () => {
  it("adds event auto_tags to selectedTagIds when event is selected", async () => {
    const pinia = createPinia();
    setActivePinia(pinia);
    useCatalogStore(pinia).replaceSnapshot(CATALOG);
    const reviewStore = useReviewStore(pinia);
    const spy = vi.spyOn(reviewStore, "updateExpense").mockResolvedValue();

    const wrapper = mount(ExpenseEditSheet, {
      props: { open: true, expense: EXPENSE, suggestions: [] },
      global: { plugins: [pinia], stubs: { Teleport: TELEPORT_STUB, CategorySheet: true } },
    });

    const select = wrapper.find('[data-testid="event-select"]');
    await select.setValue("5");
    await select.trigger("change");
    await wrapper.find('[data-testid="save-btn"]').trigger("click");
    await flushPromises();

    expect(spy).toHaveBeenCalledTimes(1);
    const payload = spy.mock.calls[0][1];
    expect(payload.tag_ids).toContain(99);
  });
});

describe("ExpenseEditSheet — inactive items visibility", () => {
  it("shows inactive tag in toggle row when it is attached to the expense", () => {
    const { wrapper } = mountSheet({
      expense: { ...EXPENSE, tags: [{ id: 3, name: "archived" }] },
    });
    expect(wrapper.find('[data-testid="tag-toggle-3"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="tag-toggle-3"]').classes()).toContain("is-on");
  });

  it("does not show inactive tag when it is not attached to the expense", () => {
    const { wrapper } = mountSheet();
    expect(wrapper.find('[data-testid="tag-toggle-3"]').exists()).toBe(false);
  });

  it("shows inactive event option when it is attached to the expense", () => {
    const { wrapper } = mountSheet({
      expense: { ...EXPENSE, event_id: 6, event_name: "OldEvent" },
    });
    const options = wrapper.find('[data-testid="event-select"]').findAll("option");
    expect(options.some((o) => o.element.value === "6")).toBe(true);
  });

  it("does not show inactive event option when it is not attached to the expense", () => {
    const { wrapper } = mountSheet();
    const options = wrapper.find('[data-testid="event-select"]').findAll("option");
    expect(options.some((o) => o.element.value === "6")).toBe(false);
  });
});

describe("ExpenseEditSheet — event removal clears auto_tags", () => {
  async function mountWithSpy() {
    const pinia = createPinia();
    setActivePinia(pinia);
    useCatalogStore(pinia).replaceSnapshot(CATALOG);
    const reviewStore = useReviewStore(pinia);
    const spy = vi.spyOn(reviewStore, "updateExpense").mockResolvedValue();
    const wrapper = mount(ExpenseEditSheet, {
      props: { open: true, expense: EXPENSE, suggestions: [] },
      global: { plugins: [pinia], stubs: { Teleport: TELEPORT_STUB, CategorySheet: true } },
    });
    return { wrapper, spy };
  }

  it("removes event auto_tags when event is cleared", async () => {
    const { wrapper, spy } = await mountWithSpy();
    const select = wrapper.find('[data-testid="event-select"]');
    await select.setValue("5");
    await select.trigger("change");
    await select.setValue("");
    await select.trigger("change");
    await wrapper.find('[data-testid="save-btn"]').trigger("click");
    await flushPromises();
    expect(spy.mock.calls[0][1].tag_ids).not.toContain(99);
  });

  it("removes previous event auto_tags when switching to another event", async () => {
    const CATALOG_TWO_EVENTS = {
      ...CATALOG,
      events: [
        { id: 5, name: "Trip", date_from: "2026-01-01", date_to: "2026-12-31", is_active: true, auto_tags: [99] },
        { id: 7, name: "Other", date_from: "2026-01-01", date_to: "2026-12-31", is_active: true, auto_tags: [88] },
      ],
      tags: [...CATALOG.tags, { id: 88, name: "other-tag", is_active: true }],
    };
    const pinia = createPinia();
    setActivePinia(pinia);
    useCatalogStore(pinia).replaceSnapshot(CATALOG_TWO_EVENTS);
    const reviewStore = useReviewStore(pinia);
    const spy = vi.spyOn(reviewStore, "updateExpense").mockResolvedValue();
    const wrapper = mount(ExpenseEditSheet, {
      props: { open: true, expense: EXPENSE, suggestions: [] },
      global: { plugins: [pinia], stubs: { Teleport: TELEPORT_STUB, CategorySheet: true } },
    });
    const select = wrapper.find('[data-testid="event-select"]');
    await select.setValue("5");
    await select.trigger("change");
    await select.setValue("7");
    await select.trigger("change");
    await wrapper.find('[data-testid="save-btn"]').trigger("click");
    await flushPromises();
    const tag_ids = spy.mock.calls[0][1].tag_ids;
    expect(tag_ids).not.toContain(99);
    expect(tag_ids).toContain(88);
  });
});

describe("ExpenseEditSheet — event selector reactivity after catalog changes", () => {
  it("inactive event is not shown in selector when not attached to expense", () => {
    const { wrapper } = mountSheet();
    const options = wrapper.find('[data-testid="event-select"]').findAll("option");
    expect(options.some((o) => o.element.value === "6")).toBe(false);
  });

  it("reactivated event (outside ±30d window) appears in selector without page reload", async () => {
    const pinia = createPinia();
    setActivePinia(pinia);
    const catalog = useCatalogStore(pinia);
    catalog.replaceSnapshot(CATALOG);
    const wrapper = mount(ExpenseEditSheet, {
      props: { open: true, expense: EXPENSE, suggestions: [] },
      global: { plugins: [pinia], stubs: { Teleport: TELEPORT_STUB, CategorySheet: true } },
    });

    let options = wrapper.find('[data-testid="event-select"]').findAll("option");
    expect(options.some((o) => o.element.value === "6")).toBe(false);

    catalog.replaceSnapshot({
      ...CATALOG,
      events: [
        CATALOG.events.find((e) => e.id === 5),
        { id: 6, name: "OldEvent", date_from: "2025-01-01", date_to: "2025-12-31", auto_attach_enabled: false, is_active: true },
      ],
    });
    await nextTick();

    options = wrapper.find('[data-testid="event-select"]').findAll("option");
    expect(options.some((o) => o.element.value === "6")).toBe(true);
  });

  it("deactivated event disappears from selector without page reload", async () => {
    const pinia = createPinia();
    setActivePinia(pinia);
    const catalog = useCatalogStore(pinia);
    catalog.replaceSnapshot(CATALOG);
    const wrapper = mount(ExpenseEditSheet, {
      props: { open: true, expense: EXPENSE, suggestions: [] },
      global: { plugins: [pinia], stubs: { Teleport: TELEPORT_STUB, CategorySheet: true } },
    });

    let options = wrapper.find('[data-testid="event-select"]').findAll("option");
    expect(options.some((o) => o.element.value === "5")).toBe(true);

    catalog.replaceSnapshot({
      ...CATALOG,
      events: [
        { id: 5, name: "Trip", date_from: "2026-01-01", date_to: "2026-12-31", auto_attach_enabled: false, is_active: false, auto_tags: [99] },
        CATALOG.events.find((e) => e.id === 6),
      ],
    });
    await nextTick();

    options = wrapper.find('[data-testid="event-select"]').findAll("option");
    expect(options.some((o) => o.element.value === "5")).toBe(false);
  });
});

describe("ExpenseEditSheet — scope selector", () => {
  it("hides scope selector when receipt_id is null", () => {
    const { wrapper } = mountSheet({ expense: { ...EXPENSE, receipt_id: null } });
    expect(wrapper.find('[data-testid="scope-selector"]').exists()).toBe(false);
  });

  it("shows scope selector when receipt_id is set", () => {
    const { wrapper } = mountSheet({ expense: { ...EXPENSE, receipt_id: 7 } });
    expect(wrapper.find('[data-testid="scope-selector"]').exists()).toBe(true);
  });
});

describe("ExpenseEditSheet — update rule checkbox", () => {
  it("hides checkbox when has_rule is false", () => {
    const { wrapper } = mountSheet({ expense: { ...EXPENSE, has_rule: false } });
    expect(wrapper.find('[data-testid="update-rule-wrap"]').exists()).toBe(false);
  });

  it("shows checkbox when has_rule is true and receipt_id is set", () => {
    const { wrapper } = mountSheet({ expense: { ...EXPENSE, has_rule: true, receipt_id: 7 } });
    expect(wrapper.find('[data-testid="update-rule-wrap"]').exists()).toBe(true);
  });

  it("hides checkbox when has_rule is true but receipt_id is null (manual expense)", () => {
    const { wrapper } = mountSheet({ expense: { ...EXPENSE, has_rule: true, receipt_id: null } });
    expect(wrapper.find('[data-testid="update-rule-wrap"]').exists()).toBe(false);
  });
});

describe("ExpenseEditSheet — save (expense path)", () => {
  it("calls reviewStore.updateExpense with correct payload and emits close", async () => {
    const pinia = createPinia();
    setActivePinia(pinia);
    useCatalogStore(pinia).replaceSnapshot(CATALOG);
    const reviewStore = useReviewStore(pinia);
    const spy = vi.spyOn(reviewStore, "updateExpense").mockResolvedValue();

    const wrapper = mount(ExpenseEditSheet, {
      props: { open: true, expense: EXPENSE, suggestions: [] },
      global: { plugins: [pinia], stubs: { Teleport: TELEPORT_STUB, CategorySheet: true } },
    });

    await wrapper.find('[data-testid="save-btn"]').trigger("click");
    await flushPromises();

    expect(spy).toHaveBeenCalledWith(42, expect.objectContaining({ category_id: 10 }), expect.anything());
    expect(wrapper.emitted("close")).toBeTruthy();
  });

  it("includes edited comment in the update payload", async () => {
    const pinia = createPinia();
    setActivePinia(pinia);
    useCatalogStore(pinia).replaceSnapshot(CATALOG);
    const reviewStore = useReviewStore(pinia);
    const spy = vi.spyOn(reviewStore, "updateExpense").mockResolvedValue();

    const wrapper = mount(ExpenseEditSheet, {
      props: { open: true, expense: EXPENSE, suggestions: [] },
      global: { plugins: [pinia], stubs: { Teleport: TELEPORT_STUB, CategorySheet: true } },
    });

    await wrapper.find('[data-testid="comment-input"]').setValue("updated comment");
    await wrapper.find('[data-testid="save-btn"]').trigger("click");
    await flushPromises();

    expect(spy).toHaveBeenCalledWith(
      42,
      expect.objectContaining({ comment: "updated comment" }),
      expect.objectContaining({ comment: "updated comment" }),
    );
    expect(useCommentsStore(pinia).dirtyFlag).toBe(true);
  });

  it("leaves the comment suggestions alone when the comment did not change", async () => {
    const pinia = createPinia();
    setActivePinia(pinia);
    useCatalogStore(pinia).replaceSnapshot(CATALOG);
    vi.spyOn(useReviewStore(pinia), "updateExpense").mockResolvedValue();

    const wrapper = mount(ExpenseEditSheet, {
      props: { open: true, expense: { ...EXPENSE, comment: "same" }, suggestions: [] },
      global: { plugins: [pinia], stubs: { Teleport: TELEPORT_STUB, CategorySheet: true } },
    });

    await wrapper.find('[data-testid="save-btn"]').trigger("click");
    await flushPromises();

    expect(useCommentsStore(pinia).dirtyFlag).toBe(false);
  });
});

describe("ExpenseEditSheet — rule mode", () => {
  const RULE_ITEM = {
    id: 7,
    expense_id: 42,
    category_id: 11,
    tags: [{ id: 2, name: "health" }],
  };

  function mountRule(ruleItem = RULE_ITEM) {
    const { pinia, wrapper } = mountSheet({ expense: null, ruleItem });
    const approve = vi.spyOn(reviewApi, "approveRule").mockResolvedValue({ updated_expenses_count: 1 });
    const edit = vi.spyOn(expenseCorrections, "editExpense").mockResolvedValue({});
    const toast = vi.spyOn(useToastStore(pinia), "show");
    return { pinia, wrapper, approve, edit, toast };
  }

  async function clickSave(wrapper) {
    await wrapper.find('[data-testid="save-btn"]').trigger("click");
    await flushPromises();
  }

  it("shows only the category and tags", () => {
    const { wrapper } = mountRule();
    expect(wrapper.find('[data-testid="category-chip"]').text()).toContain("cafe");
    expect(wrapper.find('[data-testid="tag-toggle-2"]').classes()).toContain("is-on");
    expect(wrapper.find('[data-testid="event-select"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="comment-input"]').exists()).toBe(false);
  });

  it("saves the category and tags with one approval and no expense write", async () => {
    const { wrapper, approve, edit } = mountRule();
    await wrapper.find('[data-testid="tag-toggle-1"]').trigger("click");
    wrapper.findComponent({ name: "CategorySheet" }).vm.$emit("select", 10);
    await clickSave(wrapper);

    expect(approve.mock.calls).toEqual([[7, 10, [2, 1]]]);
    expect(edit).not.toHaveBeenCalled();
    expect(wrapper.emitted("close")).toHaveLength(1);
  });

  it("sends an empty tag list when every tag is removed", async () => {
    const { wrapper, approve } = mountRule();
    await wrapper.find('[data-testid="tag-toggle-2"]').trigger("click");
    await clickSave(wrapper);
    expect(approve.mock.calls).toEqual([[7, 11, []]]);
  });

  it("drops a rule tag that was hidden after the list was loaded", async () => {
    const { wrapper, approve } = mountRule({ ...RULE_ITEM, tags: [{ id: 2 }, { id: 3 }] });
    expect(wrapper.find('[data-testid="tag-toggle-3"]').exists()).toBe(false);
    await clickSave(wrapper);
    expect(approve.mock.calls).toEqual([[7, 11, [2]]]);
  });

  it("approves a rule that has no expense ID", async () => {
    const { wrapper, approve, edit } = mountRule({ ...RULE_ITEM, id: 99, expense_id: null });
    await clickSave(wrapper);
    expect(approve.mock.calls).toEqual([[99, 11, [2]]]);
    expect(edit).not.toHaveBeenCalled();
    expect(wrapper.emitted("close")).toHaveLength(1);
  });

  it("keeps the sheet open with its draft after a failure, and a retry saves it", async () => {
    const { wrapper, approve, edit, toast } = mountRule();
    approve.mockRejectedValueOnce(new Error("Server error"));
    await wrapper.find('[data-testid="tag-toggle-1"]').trigger("click");
    wrapper.findComponent({ name: "CategorySheet" }).vm.$emit("select", 10);
    await clickSave(wrapper);

    expect(toast.mock.calls).toEqual([["Server error", "error"]]);
    expect(wrapper.emitted("close")).toBeFalsy();
    expect(wrapper.find('[data-testid="category-chip"]').text()).toContain("groceries");
    expect(wrapper.find('[data-testid="tag-toggle-1"]').classes()).toContain("is-on");

    await clickSave(wrapper);
    expect(approve.mock.calls).toEqual([[7, 10, [2, 1]], [7, 10, [2, 1]]]);
    expect(edit).not.toHaveBeenCalled();
    expect(wrapper.emitted("close")).toHaveLength(1);
  });
});

describe("ExpenseEditSheet — reopening", () => {
  it("starts again on the 'Only this' scope", async () => {
    const { wrapper } = mountSheet({ expense: { ...EXPENSE, receipt_id: 9 } });
    await wrapper.find('input[type="radio"][value="all"]').setValue();
    await wrapper.setProps({ open: false });
    await wrapper.setProps({ open: true });
    expect(wrapper.find('input[type="radio"][value="single"]').element.checked).toBe(true);
  });
});

describe("ExpenseEditSheet — date field", () => {
  const MANUAL = { ...EXPENSE, datetime: "2026-05-10 18:45:12+02:00" };

  function mountWithSpies(expense) {
    const pinia = createPinia();
    setActivePinia(pinia);
    useCatalogStore(pinia).replaceSnapshot(CATALOG);
    const reviewStore = useReviewStore(pinia);
    const updateSpy = vi.spyOn(reviewStore, "updateExpense").mockResolvedValue();
    const wrapper = mount(ExpenseEditSheet, {
      props: { open: true, expense, suggestions: [] },
      global: { plugins: [pinia], stubs: { Teleport: TELEPORT_STUB, CategorySheet: true } },
    });
    return { wrapper, updateSpy };
  }

  it("is shown for a manual expense, prefilled with the stored date", () => {
    const { wrapper } = mountWithSpies(MANUAL);
    const input = wrapper.find('[data-testid="date-input"]');
    expect(input.exists()).toBe(true);
    expect(input.element.value).toBe("2026-05-10");
  });

  it("is hidden for a receipt-backed expense", () => {
    const { wrapper } = mountWithSpies({ ...MANUAL, receipt_id: 7 });
    expect(wrapper.find('[data-testid="date-block"]').exists()).toBe(false);
  });

  it("is hidden on the rule item path", () => {
    const { wrapper } = mountWithSpies(null);
    expect(wrapper.find('[data-testid="date-block"]').exists()).toBe(false);
  });

  it("leaves the date out of the patch when it is unchanged", async () => {
    const { wrapper, updateSpy } = mountWithSpies(MANUAL);
    await wrapper.find('[data-testid="save-btn"]').trigger("click");
    await flushPromises();
    expect(updateSpy.mock.calls[0][1]).not.toHaveProperty("expense_date");
    expect(updateSpy.mock.calls[0][2]).not.toHaveProperty("datetime");
  });

  it("sends a changed date and patches the list item keeping time and offset", async () => {
    const { wrapper, updateSpy } = mountWithSpies(MANUAL);
    await wrapper.find('[data-testid="date-input"]').setValue("2026-05-03");
    await wrapper.find('[data-testid="save-btn"]').trigger("click");
    await flushPromises();
    expect(updateSpy).toHaveBeenCalledWith(
      42,
      expect.objectContaining({ expense_date: "2026-05-03" }),
      expect.objectContaining({ datetime: "2026-05-03 18:45:12+02:00" }),
    );
  });

  it("refuses to save an empty date", async () => {
    const { wrapper, updateSpy } = mountWithSpies(MANUAL);
    await wrapper.find('[data-testid="date-input"]').setValue("");
    await wrapper.find('[data-testid="save-btn"]').trigger("click");
    await flushPromises();
    expect(updateSpy).not.toHaveBeenCalled();
    expect(wrapper.emitted("close")).toBeFalsy();
  });
});

describe("ExpenseEditSheet — category decisions", () => {
  it.each([
    ["a receipt expense", { ...EXPENSE, receipt_id: 7, has_rule: true }],
    ["a manual expense", EXPENSE],
  ])("distinguishes an untouched category from selecting the same one on %s", async (_name, expense) => {
    const { pinia, wrapper } = mountSheet({ expense });
    const save = vi.spyOn(useReviewStore(pinia), "updateExpense").mockResolvedValue();

    await wrapper.find('[data-testid="tag-toggle-2"]').trigger("click");
    await wrapper.find('[data-testid="save-btn"]').trigger("click");
    await flushPromises();
    expect(save.mock.calls[0][1]).toMatchObject({ category_id: 10, category_selected: false });
    expect(save.mock.calls[0][2]).not.toHaveProperty("category_id");

    await wrapper.find('[data-testid="category-chip"]').trigger("click");
    wrapper.findComponent({ name: "CategorySheet" }).vm.$emit("select", 10);
    await wrapper.find('[data-testid="save-btn"]').trigger("click");
    await flushPromises();
    expect(save.mock.calls[1][1]).not.toHaveProperty("category_selected");
    expect(save.mock.calls[1][2]).toMatchObject({ category_id: 10, category_name: "groceries" });
  });
});

describe("ExpenseEditSheet — make this a rule", () => {
  it("opens the rule sheet for this expense above the dimmed edit sheet", async () => {
    const prefill = vi.spyOn(recurringApi, "fetchPrefill").mockResolvedValue(makePrefill());
    const { wrapper } = mountSheet();
    expect(wrapper.find('[data-testid="rule-sheet"]').exists()).toBe(false);
    await wrapper.find('[data-testid="make-rule-btn"]').trigger("click");
    await flushPromises();
    expect(prefill).toHaveBeenCalledWith({ expense_id: 42 });
    expect(wrapper.find('[data-testid="rule-sheet"]').exists()).toBe(true);
    expect(wrapper.find('[data-testid="expense-edit-sheet"]').classes()).toContain("sheet-dimmed");
  });

  it("is not offered for a receipt correction", () => {
    const { wrapper } = mountSheet({ expense: { ...EXPENSE, review_kind: "expense_correction" } });
    expect(wrapper.find('[data-testid="make-rule-btn"]').exists()).toBe(false);
  });

  it("is not offered while correcting a rule", () => {
    const { wrapper } = mountSheet({ expense: null, ruleItem: { id: 1, category_id: 10, tags: [] } });
    expect(wrapper.find('[data-testid="make-rule-btn"]').exists()).toBe(false);
  });
});
