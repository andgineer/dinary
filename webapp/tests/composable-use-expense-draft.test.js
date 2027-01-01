import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { effectScope, nextTick } from "vue";
import { createPinia, setActivePinia } from "pinia";
import { expenseDatetime, useExpenseDraft } from "../src/composables/useExpenseDraft.js";
import { useCatalogStore } from "../src/stores/catalog.js";

beforeEach(async () => {
  await allure.epic("Expenses");
  await allure.feature("Frontend");
  await allure.story("useExpenseDraft");
});

const SNAPSHOT = {
  catalog_version: 1,
  category_groups: [
    { id: 1, name: "food" },
    { id: 2, name: "transport" },
  ],
  categories: [
    { id: 10, group_id: 1, name: "groceries" },
    { id: 11, group_id: 1, name: "cafe" },
    { id: 12, group_id: 2, name: "taxi" },
  ],
  events: [
    { id: 100, name: "year", date_from: "2026-01-01", date_to: "2026-12-31", auto_attach_enabled: true },
    { id: 101, name: "trip", date_from: "2026-12-01", date_to: "2026-12-05", auto_attach_enabled: true },
    { id: 102, name: "party", date_from: "2026-12-15", date_to: "2026-12-15", auto_attach_enabled: false },
    { id: 103, name: "ancient", date_from: "2024-01-01", date_to: "2024-12-31", auto_attach_enabled: true },
  ],
  tags: [],
};

let scope;
let catalog;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date(2026, 11, 15, 12) });
  localStorage.clear();
  setActivePinia(createPinia());
  catalog = useCatalogStore();
  catalog.replaceSnapshot(SNAPSHOT);
  catalog.applyExpenseDefaults({ default_group_id: 1, default_category_ids: { 1: 10, 2: 12 } });
  scope = effectScope();
});

afterEach(() => {
  scope.stop();
  vi.useRealTimers();
});

const makeDraft = () => scope.run(useExpenseDraft);

describe("useExpenseDraft: category", () => {
  it("starts on the default category of the default group", () => {
    const draft = makeDraft();
    expect(draft.categoryId.value).toBeNull();
    draft.applyDefaults();
    expect(draft.categoryId.value).toBe(10);
  });

  it("lets a picked category beat the default until the draft is reset", () => {
    const draft = makeDraft();
    draft.pickCategory(12);
    draft.applyDefaults();
    expect(draft.categoryId.value).toBe(12);
    draft.reset();
    expect(draft.categoryId.value).toBe(10);
  });

  it("ignores a pick of an unknown category", () => {
    const draft = makeDraft();
    draft.applyDefaults();
    draft.pickCategory(999);
    expect(draft.categoryId.value).toBe(10);
  });

  it("keeps the last category after a reset while no default is known", () => {
    localStorage.clear();
    setActivePinia(createPinia());
    useCatalogStore().replaceSnapshot(SNAPSHOT);
    const draft = makeDraft();
    draft.pickCategory(12);
    draft.reset();
    expect(draft.categoryId.value).toBe(12);
  });

  it.each([[11, 11], [12, null]])(
    "after picking %s a default group without a default category leaves %s",
    (picked, left) => {
      catalog.applyExpenseDefaults({ default_group_id: 1, default_category_ids: {} });
      const draft = makeDraft();
      draft.pickCategory(picked);
      draft.reset();
      expect(draft.categoryId.value).toBe(left);
    },
  );
});

describe("useExpenseDraft: event", () => {
  it("attaches the shortest event covering the date and follows the date", async () => {
    const draft = makeDraft();
    draft.applyDefaults();
    expect(draft.eventId.value).toBe(100);
    draft.date.value = "2026-12-03";
    await nextTick();
    expect(draft.eventId.value).toBe(101);
    draft.date.value = "2023-01-01";
    await nextTick();
    expect(draft.eventId.value).toBeNull();
  });

  it("does not attach an event too old to be offered", async () => {
    const draft = makeDraft();
    draft.date.value = "2024-05-05";
    await nextTick();
    expect(draft.eventId.value).toBeNull();
  });

  it("keeps a picked event when the date changes, until it is removed", async () => {
    const draft = makeDraft();
    draft.applyDefaults();
    draft.toggleEvent(102);
    draft.date.value = "2026-12-03";
    await nextTick();
    expect(draft.eventId.value).toBe(102);

    draft.toggleEvent(102);
    expect(draft.eventId.value).toBeNull();
    draft.date.value = "2026-12-04";
    await nextTick();
    expect(draft.eventId.value).toBe(101);
  });
});

describe("useExpenseDraft: entry", () => {
  it("builds the entry to queue", () => {
    const draft = makeDraft();
    draft.applyDefaults();
    draft.amount.value = " 12,5";
    draft.currency.value = "EUR";
    draft.comment.value = " lunch ";
    draft.tagIds.value = ["3"];
    draft.date.value = "2026-12-14";
    expect(draft.buildEntry()).toEqual({
      entry: {
        amount: 12.5,
        currency: "EUR",
        category_id: 10,
        event_id: 100,
        tag_ids: [3],
        category_name: "groceries",
        comment: "lunch",
        expense_datetime: expenseDatetime("2026-12-14"),
      },
    });
  });

  it.each(["", "abc", "0", "-1"])("rejects the amount %j", (amount) => {
    const draft = makeDraft();
    draft.applyDefaults();
    draft.amount.value = amount;
    expect(draft.buildEntry()).toEqual({ error: "Enter a valid amount" });
  });

  it("asks for a category when there is none", () => {
    const draft = makeDraft();
    draft.amount.value = "5";
    expect(draft.buildEntry()).toEqual({ error: "Select a category" });
  });

  it("clears everything but the currency on reset", () => {
    const draft = makeDraft();
    draft.amount.value = "5";
    draft.currency.value = "EUR";
    draft.comment.value = "x";
    draft.tagIds.value = [1];
    draft.date.value = "2026-12-03";
    draft.reset();
    expect(draft.amount.value).toBe("");
    expect(draft.comment.value).toBe("");
    expect(draft.tagIds.value).toEqual([]);
    expect(draft.date.value).toBe("2026-12-15");
    expect(draft.currency.value).toBe("EUR");
  });
});

describe("expenseDatetime", () => {
  it.each([[-120, "+02:00"], [0, "+00:00"], [210, "-03:30"]])(
    "writes the offset of %s minutes as %s",
    (offset, text) => {
      const now = new Date(2026, 11, 15, 7, 8, 9);
      vi.spyOn(now, "getTimezoneOffset").mockReturnValue(offset);
      expect(expenseDatetime("2026-05-04", now)).toBe(`2026-05-04T07:08:09${text}`);
    },
  );
});
