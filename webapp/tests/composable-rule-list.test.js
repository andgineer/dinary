import { beforeEach, describe, expect, it } from "vitest";
import { arrangeRules } from "../src/composables/ruleList.js";
import { makePaymentRule, makeRule, rsd } from "./_recurringFixtures.js";

beforeEach(async () => {
  await allure.epic("Recurring");
  await allure.feature("Frontend");
  await allure.story("ruleList");
});

const TODAY = new Date(2026, 11, 22, 23, 30);
const ids = (rules) => rules.map((rule) => rule.id);
const all = (rules) => ids(arrangeRules(rules, TODAY).all);
const nearest = (rules) => ids(arrangeRules(rules, TODAY).nearest);
const paidOn = (day) => ({ date: day, totals: rsd(3600) });
const missed = (id, day) => makePaymentRule({ id, cycle_date: day, next_date: day });
const expected = (id, day) => makePaymentRule({ id, status: "expected", cycle_date: day, next_date: day });
const paid = (id, day, next, cycle = day) =>
  makePaymentRule({ id, status: "recorded", cycle_date: cycle, next_date: next, last: paidOn(day) });
const marked = (id, cycle, next = null) =>
  makePaymentRule({ id, status: "settled", cycle_date: cycle, next_date: next });

describe("arrangeRules: order", () => {
  it("puts the overdue first, then the recently paid and the upcoming by day, paused last", () => {
    const rules = [
      makeRule({ id: 1, paused: true, status: "paused", next_date: null }),
      paid(2, "2026-12-08", "2027-01-08"),
      expected(3, "2026-12-26"),
      paid(4, "2026-12-18", "2027-01-18"),
      missed(5, "2026-12-21"),
      makeRule({ id: 6, status: "due", next_date: "2026-12-10" }),
      expected(7, "2027-03-01"),
    ];
    expect(all(rules)).toEqual([6, 5, 4, 3, 2, 7, 1]);
  });

  it("puts a rule the server is still working out at today", () => {
    const updating = makeRule({ id: 1, status: null, next_date: null, last: null });
    expect(all([expected(2, "2026-12-23"), updating, missed(3, "2026-12-15")])).toEqual([3, 1, 2]);
  });
});

describe("arrangeRules: nearest", () => {
  it("fills up to three with the nearest later payments", () => {
    const rules = [
      paid(1, "2026-12-01", "2027-02-01"),
      paid(2, "2026-12-08", "2027-01-08"),
      paid(3, "2026-12-09", "2027-01-09"),
      missed(4, "2026-12-15"),
    ];
    expect(nearest(rules)).toEqual([4, 2, 3]);
  });

  it("shows everything due within 7 days, however many", () => {
    const rules = [
      expected(1, "2026-12-29"),
      expected(2, "2026-12-28"),
      expected(3, "2026-12-27"),
      missed(4, "2026-12-14"),
      expected(5, "2026-12-30"),
    ];
    expect(nearest(rules)).toEqual([4, 3, 2, 1]);
  });

  it("keeps a paid rule for 7 days after its payment", () => {
    const rules = [
      missed(1, "2026-12-13"),
      paid(2, "2026-12-15", "2027-01-15"),
      paid(3, "2026-12-20", "2027-01-20"),
      paid(4, "2026-12-19", "2027-12-19"),
      paid(5, "2026-12-14", "2027-01-14"),
    ];
    expect(nearest(rules)).toEqual([1, 2, 4, 3]);
  });

  it("keeps a payment made late or early near its own day and near its due day", () => {
    const rules = [
      paid(1, "2026-12-21", "2027-01-08", "2026-12-08"),
      paid(2, "2026-12-12", "2027-01-18", "2026-12-18"),
      paid(3, "2026-12-19", "2027-02-02", "2027-01-02"),
      expected(4, "2026-12-24"),
      expected(5, "2027-01-02"),
    ];
    expect(nearest(rules)).toEqual([2, 3, 1, 4]);
  });

  it("keeps a supply bought within the last 7 days", () => {
    const bought = makeRule({ id: 9, status: "expected", next_date: "2027-02-01", last: paidOn("2026-12-20") });
    const later = [1, 2, 3].map((id) => expected(id, "2027-01-10"));
    expect(nearest([...later, bought])).toEqual([9, 1, 2]);
  });

  it("shows every overdue payment, however old", () => {
    const old = [1, 2, 3, 4].map((id) => missed(id, "2026-10-02"));
    expect(nearest([...old, expected(5, "2027-02-01")])).toEqual([1, 2, 3, 4]);
  });

  it("keeps cycles just marked as paid in sight, however old, so that they can be undone", () => {
    expect(nearest([1, 2, 3, 4].map((id) => marked(id, "2026-12-08")))).toEqual([1, 2, 3, 4]);
  });

  it("does not count paused rules as due", () => {
    const paused = (id) => makePaymentRule({ id, paused: true, status: "paused" });
    expect(nearest([1, 2, 3, 4].map(paused))).toEqual([1, 2, 3]);
  });
});
