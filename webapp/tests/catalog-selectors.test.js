import { beforeEach, describe, expect, it } from "vitest";
import * as selectors from "../src/stores/catalog/selectors.js";

beforeEach(async () => {
  await allure.epic("Catalog");
  await allure.feature("Frontend");
  await allure.story("Catalog selectors");
});

const SNAPSHOT = {
  category_groups: [
    { id: 1, code: "food", name: "Food", sort_order: 2 },
    { id: 2, code: "home", name: "Home", sort_order: 1 },
  ],
  categories: [
    { id: 10, code: "cafe", name: "Cafe", group: "Food", group_id: 1, is_active: true, is_hidden: false },
    { id: 11, code: "apple", name: "Apple", group: "Food", group_id: 1, is_active: true, is_hidden: false },
    { id: 12, code: "carpet", name: "Carpet", group: "Home", group_id: 2, is_active: true, is_hidden: false },
    { id: 13, code: "candy", name: "Candy", group: "Food", group_id: 1, is_active: false, is_hidden: false },
    { id: 14, code: "caviar", name: "Caviar", group: "Food", group_id: 1, is_active: true, is_hidden: true },
    { id: 15, code: "cart", name: "Cart", group: "Home", group_id: 2, is_active: false, is_retired: true },
  ],
  frequent_categories: [
    { id: 14, name: "Caviar" },
    { id: 12, name: "old name" },
    { id: 99, name: "gone" },
  ],
};

const event = (id, from, to, extra = {}) => ({
  id,
  date_from: from,
  date_to: to,
  auto_attach_enabled: true,
  is_active: true,
  ...extra,
});
const ids = (items) => items.map((item) => item.id);

describe("category selectors", () => {
  it("lists visible categories by group order, then by name", () => {
    const visible = selectors.visibleCategories(SNAPSHOT);
    expect(ids(visible)).toEqual([12, 11, 10]);
    expect(visible[0]).toEqual({
      id: 12,
      code: "carpet",
      name: "Carpet",
      group_id: 2,
      group_name: "Home",
      group_code: "home",
      group_sort_order: 1,
    });
  });

  it("treats a category without an active flag as active", () => {
    const snapshot = { category_groups: [], categories: [{ id: 1, name: "old", group_id: 5 }] };
    expect(selectors.visibleCategories(snapshot)).toMatchObject([
      { id: 1, group_code: "", group_sort_order: 0 },
    ]);
  });

  it("searches everything but retired categories, active ones first", () => {
    expect(ids(selectors.searchCategories(SNAPSHOT, " CA "))).toEqual([10, 12, 14, 13]);
    expect(selectors.searchCategories(SNAPSHOT, "  ")).toEqual([]);
  });

  it("finds any category by id but picks only a visible one", () => {
    expect(selectors.findCategoryById(SNAPSHOT, "13").name).toBe("Candy");
    expect(selectors.findCategoryById(SNAPSHOT, 99)).toBeNull();
    expect(selectors.findVisibleCategory(SNAPSHOT, "10").name).toBe("Cafe");
    for (const id of [13, 14, 99, null]) {
      expect(selectors.findVisibleCategory(SNAPSHOT, id)).toBeNull();
    }
  });

  it("offers frequent categories that are visible, under their current names", () => {
    expect(selectors.frequentCategories(SNAPSHOT)).toEqual([{ id: 12, name: "Carpet" }]);
  });
});

describe("event selectors", () => {
  it("finds an event by id", () => {
    const snapshot = { events: [event(1, "2026-04-01", "2026-04-10")] };
    expect(selectors.findEventById(snapshot, "1").id).toBe(1);
    expect(selectors.findEventById(snapshot, 2)).toBeNull();
    expect(selectors.findEventById(snapshot, null)).toBeNull();
  });

  it("splits the events of the last days into active, newest first, and inactive", () => {
    const today = new Date(2026, 4, 10, 23, 30);
    const snapshot = {
      events: [
        event(1, "2026-04-01", "2026-04-30"),
        event(2, "2026-04-01", "2026-04-29"),
        event(3, "2026-05-01", "2026-06-01"),
        event(4, "2026-04-01", "2026-05-02", { is_active: false }),
        event(5, "2026-01-01", "2026-01-02", { is_active: false }),
      ],
    };
    expect(ids(selectors.activeEventsLast(snapshot, 10, today))).toEqual([3, 1]);
    expect(ids(selectors.inactiveEventsLast(snapshot, 10, today))).toEqual([4]);
  });

  it("attaches active events covering the day, the shortest first", () => {
    const snapshot = {
      events: [
        event(1, "2026-01-01", "2026-12-31"),
        event(2, "2026-04-05", "2026-04-10"),
        event(3, "2026-04-05", "2026-04-06", { auto_attach_enabled: false }),
        event(4, "2026-04-05", "2026-04-06", { is_active: false }),
      ],
    };
    const on = (day) => ids(selectors.autoAttachEventsOn(snapshot, day));
    expect(on("2026-04-05")).toEqual([2, 1]);
    expect(on("2026-04-10")).toEqual([2, 1]);
    expect(on("2026-04-11")).toEqual([1]);
    expect(on("2027-01-01")).toEqual([]);
  });
});
