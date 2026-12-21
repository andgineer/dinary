import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount } from "@vue/test-utils";
import ReminderRow from "../src/components/ReminderRow.vue";
import { makePaymentRule, makeRule, plainText, rsd } from "./_recurringFixtures.js";

beforeEach(async () => {
  await allure.epic("Recurring");
  await allure.feature("Frontend");
  await allure.story("ReminderRow");
});

beforeEach(() => {
  vi.useFakeTimers({ now: new Date(2026, 11, 15, 12) });
});

afterEach(() => {
  vi.useRealTimers();
});

const mountRow = (rule, props = {}) => mount(ReminderRow, { props: { rule, ...props } });

describe("ReminderRow", () => {
  it.each([
    [
      { status: "recorded", next_date: "2027-01-08", last: { date: "2026-12-08", totals: rsd(3600) } },
      "Internet Paid Dec 8 · 3,600 RSD Next Jan 8, 2027 Edit rule",
    ],
    [{ status: "missing" }, "Internet Not paid Last paid Nov 8 · 3,600 RSD Was due Dec 8 · 3,600 RSD Edit rule Mark as paid"],
    [{ status: "due" }, "Internet Not paid Last paid Nov 8 · 3,600 RSD Due Dec 8 · 3,600 RSD Edit rule"],
    [{ status: "expected", amount: null }, "Internet Not paid Last paid Nov 8 · 3,600 RSD Due Dec 8 Edit rule"],
    [
      { status: "settled", next_date: "2027-01-08" },
      "Internet Marked as paid Last paid Nov 8 · 3,600 RSD Next Jan 8, 2027 Edit rule Undo",
    ],
    [{ status: "settled", next_date: null }, "Internet Marked as paid Last paid Nov 8 · 3,600 RSD Edit rule Undo"],
    [{ paused: true, status: "paused" }, "Internet Paused Last paid Nov 8 · 3,600 RSD Edit rule"],
    [{ status: null, cycle_date: null, next_date: null, last: null }, "Internet updating… Edit rule"],
    [{ status: "missing", last: null, amount: null }, "Internet Not paid No entries Was due Dec 8 Edit rule Mark as paid"],
  ])("says how a payment stands: %o", (fields, text) => {
    expect(plainText(mountRow(makePaymentRule(fields)))).toBe(text);
  });

  it("says when to restock a supply", () => {
    expect(plainText(mountRow(makeRule({ status: "due" })))).toBe(
      "Coffee Time to buy Last bought Dec 5 · 900 RSD Next Dec 15 Edit rule",
    );
    expect(plainText(mountRow(makeRule()))).toContain("Not needed yet");
  });

  it("names an entry that could be the payment", () => {
    const entry = { expense_id: 9, date: "2026-12-07", label: null, amount: 5000, currency: "RSD" };
    const wrapper = mountRow(makePaymentRule({ status: "review", candidates: [entry] }));
    expect(plainText(wrapper)).toContain("Possible match: Dec 7 · 5,000 RSD");
  });

  it("marks only what needs a look", () => {
    const looks = (rule) => mountRow(rule).classes().includes("needs-look");
    for (const status of ["missing", "due", "review"]) expect(looks(makePaymentRule({ status }))).toBe(true);
    for (const status of ["recorded", "settled", "expected", null]) {
      expect(looks(makePaymentRule({ status }))).toBe(false);
    }
  });

  it("opens the rule, marks the cycle as paid and takes the mark back", async () => {
    const wrapper = mountRow(makePaymentRule());
    await wrapper.find('[data-testid="rule-open"]').trigger("click");
    const settle = wrapper.find('[data-testid="rule-settle"]');
    expect(settle.attributes("aria-label")).toBe("Mark as paid without an entry: Internet, due Dec 8");
    await settle.trigger("click");
    await wrapper.setProps({ rule: makePaymentRule({ status: "settled" }) });
    await wrapper.find('[data-testid="rule-unsettle"]').trigger("click");
    expect(Object.keys(wrapper.emitted()).filter((name) => name !== "click")).toEqual([
      "open",
      "settle",
      "unsettle",
    ]);
  });

  it("disables marking while it cannot be saved", () => {
    const wrapper = mountRow(makePaymentRule(), { canSettle: false });
    expect(wrapper.find('[data-testid="rule-settle"]').attributes("disabled")).toBeDefined();
  });
});
