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

describe("useExpenseDraft: today", () => {
  const PARTY_ON_15 = { ...SNAPSHOT.events[2], auto_attach_enabled: true };

  afterEach(() => vi.unstubAllEnvs());

  it.each([
    ["Europe/Belgrade", "2026-12-14T23:30:00Z", "2026-12-15", 102],
    ["Europe/Belgrade", "2026-12-15T23:30:00Z", "2026-12-16", 100],
    ["America/New_York", "2026-12-16T02:00:00Z", "2026-12-15", 102],
  ])("in %s at %s is %s, for the date and for the event", (zone, instant, day, eventId) => {
    vi.stubEnv("TZ", zone);
    vi.setSystemTime(new Date(instant));
    catalog.replaceSnapshot({ ...SNAPSHOT, events: [SNAPSHOT.events[0], PARTY_ON_15] });
    const draft = makeDraft();
    draft.applyDefaults();
    expect(draft.date.value).toBe(day);
    expect(draft.eventId.value).toBe(eventId);

    draft.date.value = "";
    draft.reset();
    expect(draft.date.value).toBe(day);
    expect(draft.eventId.value).toBe(eventId);

    draft.date.value = "";
    draft.applyDefaults();
    expect(draft.eventId.value).toBe(eventId);
  });
});

describe("useExpenseDraft: left open past midnight in Belgrade", () => {
  const ON_16 = { id: 105, name: "next day", date_from: "2026-12-16", date_to: "2026-12-16", auto_attach_enabled: true };

  beforeEach(() => {
    vi.stubEnv("TZ", "Europe/Belgrade");
    vi.setSystemTime(new Date("2026-12-15T22:50:00Z"));
    catalog.replaceSnapshot({ ...SNAPSHOT, events: [SNAPSHOT.events[0], ON_16] });
  });

  afterEach(() => vi.unstubAllEnvs());

  function startedBeforeMidnight(change = () => {}) {
    const draft = makeDraft();
    draft.applyDefaults();
    draft.amount.value = "5";
    change(draft);
    vi.setSystemTime(new Date("2026-12-15T23:10:00Z"));
    return draft;
  }

  it("moves to the new day, with its event, when the user returns", () => {
    const draft = startedBeforeMidnight();
    expect(draft.date.value).toBe("2026-12-15");
    draft.followToday();
    expect(draft.date.value).toBe("2026-12-16");
    expect(draft.eventId.value).toBe(105);
  });

  it("moves to the new day, with its event, when saved without leaving", () => {
    expect(startedBeforeMidnight().buildEntry().entry).toMatchObject({
      expense_datetime: "2026-12-16T00:10:00+01:00",
      event_id: 105,
    });
  });

  it.each([
    ["another day", ["2026-12-14"], "2026-12-14", 100],
    ["the same day again", ["2026-12-14", "2026-12-15"], "2026-12-15", 100],
    ["no day", [""], "", 105],
  ])("keeps %s when picked", async (_name, picks, kept, eventId) => {
    const draft = startedBeforeMidnight((d) => picks.forEach((day) => (d.date.value = day)));
    draft.followToday();
    draft.buildEntry();
    await nextTick();
    expect(draft.date.value).toBe(kept);
    expect(draft.eventId.value).toBe(eventId);

    draft.reset();
    expect(draft.date.value).toBe("2026-12-16");
    vi.setSystemTime(new Date("2026-12-16T23:10:00Z"));
    draft.followToday();
    expect(draft.date.value).toBe("2026-12-17");
  });

  it("keeps a picked event, and an unselected one while the day stays", () => {
    const picked = startedBeforeMidnight((d) => {
      d.toggleEvent(100);
      d.toggleEvent(100);
    });
    expect(picked.buildEntry().entry.event_id).toBe(100);

    const draft = makeDraft();
    draft.applyDefaults();
    draft.toggleEvent(105);
    draft.followToday();
    expect(draft.eventId.value).toBeNull();
  });

  it("keeps the day of a queued entry being corrected", () => {
    const entry = {
      amount: 5,
      currency: "EUR",
      category_id: 12,
      category_name: "taxi",
      expense_datetime: "2026-12-15T23:40:00+01:00",
    };
    const draft = startedBeforeMidnight((d) => d.load(entry));
    draft.followToday();
    expect(draft.buildEntry().entry).toMatchObject({
      expense_datetime: entry.expense_datetime,
      event_id: null,
    });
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

describe("useExpenseDraft: queued entry", () => {
  const QUEUED = {
    id: 1,
    amount: 12.5,
    currency: "EUR",
    category_id: 12,
    event_id: null,
    tag_ids: [1, 2, 99],
    category_name: "taxi",
    comment: "home",
    expense_datetime: "2026-12-03T08:15:00+01:00",
  };

  beforeEach(() => {
    catalog.replaceSnapshot({
      ...SNAPSHOT,
      events: [...SNAPSHOT.events, { ...SNAPSHOT.events[1], id: 104, is_active: false }],
      tags: [
        { id: 1, name: "dog", is_active: true },
        { id: 2, name: "old", is_active: false },
      ],
    });
  });

  it("shows the entry's values, which the defaults leave alone", async () => {
    const draft = makeDraft();
    draft.load(QUEUED);
    draft.applyDefaults();
    await nextTick();
    expect(draft.amount.value).toBe("12.5");
    expect(draft.currency.value).toBe("EUR");
    expect(draft.date.value).toBe("2026-12-03");
    expect(draft.categoryId.value).toBe(12);
    expect(draft.eventId.value).toBeNull();
    expect(draft.comment.value).toBe("home");
  });

  it("keeps the time of day while the day stays, and drops inactive and unknown tags", () => {
    const draft = makeDraft();
    draft.load(QUEUED);
    const { entry } = draft.buildEntry();
    expect(entry.expense_datetime).toBe(QUEUED.expense_datetime);
    expect(entry.tag_ids).toEqual([1]);
    draft.date.value = "2026-12-04";
    expect(draft.buildEntry().entry.expense_datetime).toBe(expenseDatetime("2026-12-04"));
  });

  it.each([
    [101, 101],
    [103, 103],
    [104, null],
    [999, null],
  ])("turns event %s into %s", (eventId, expected) => {
    const draft = makeDraft();
    draft.load({ ...QUEUED, event_id: eventId });
    expect(draft.buildEntry().entry.event_id).toBe(expected);
  });
});

describe("expenseDatetime", () => {
  afterEach(() => vi.unstubAllEnvs());

  it.each([
    ["Europe/Belgrade", "2026-07-14T22:30:00Z", "2026-01-20", "2026-01-20T00:30:00+01:00"],
    ["Europe/Belgrade", "2026-01-20T22:30:00Z", "2026-07-14", "2026-07-14T23:30:00+02:00"],
    ["Europe/Belgrade", "2026-07-15T00:30:00Z", "2026-03-29", "2026-03-29T03:30:00+02:00"],
    ["Europe/Belgrade", "2026-07-15T05:08:09Z", "2026-07-15", "2026-07-15T07:08:09+02:00"],
    ["UTC", "2026-12-15T07:08:09Z", "2026-05-04", "2026-05-04T07:08:09+00:00"],
    ["America/St_Johns", "2026-12-15T10:38:09Z", "2026-05-04", "2026-05-04T07:08:09-02:30"],
  ])("in %s at %s dates an expense of %s as %s", (zone, instant, day, text) => {
    vi.stubEnv("TZ", zone);
    expect(expenseDatetime(day, new Date(instant))).toBe(text);
  });
});
