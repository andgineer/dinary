import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mount } from "@vue/test-utils";
import PaymentRow from "../src/components/PaymentRow.vue";
import { makeExpectation, makePayment, plainText, rsd } from "./_recurringFixtures.js";

beforeEach(async () => {
  await allure.epic("Recurring");
  await allure.feature("Frontend");
  await allure.story("PaymentRow");
});

beforeEach(() => {
  vi.useFakeTimers({ now: new Date(2026, 11, 15, 12) });
});

afterEach(() => {
  vi.useRealTimers();
});

function mountRow(row, props = {}) {
  return mount(PaymentRow, { props: { row: makePayment(row), asOf: "2026-12-15", ...props } });
}

const missing = (overrides) =>
  makeExpectation({
    suggestion_id: "calendar-12",
    label: "mobile",
    status: "missing",
    due_date: "2026-12-02",
    amount: 700,
    last: { date: "2026-11-02", totals: rsd(700) },
    history: [{ date: "2026-11-02", totals: rsd(700) }],
    entry: null,
    ...overrides,
  });

describe("PaymentRow: collapsed", () => {
  it("shows a recorded payment with its date and amount", () => {
    expect(plainText(mountRow())).toBe("Internet Paid Dec 8 · 3,600 RSD");
  });

  it("compares a group with the same part of last month", () => {
    const wrapper = mountRow({
      title: "mobile",
      status: "missing",
      discrepancy: "worth_checking",
      last: { date: "2026-12-06", totals: rsd(900) },
      current: { count: 1, totals: rsd(900) },
      previous_to_date: { through: "2026-11-15", count: 3, totals: rsd(2500) },
    });
    expect(plainText(wrapper)).toBe(
      "Mobile 1 payment · 900 RSD Last paid Dec 6 By Nov 15 · 3 payments · 2,500 RSD",
    );
  });

  it("asks about the ledger and never claims that a bill is unpaid", () => {
    const row = {
      title: "Electricity",
      status: "missing",
      discrepancy: "worth_checking",
      last: { date: "2026-11-10", totals: rsd(5200) },
      current: { count: 0, totals: [] },
      entries: [],
      expectations: [missing()],
    };
    const wrapper = mountRow(row, { expanded: true });
    expect(plainText(wrapper)).toContain(
      "Electricity No entry this month Last paid Nov 10 · 5,200 RSD",
    );
    expect(wrapper.text()).not.toMatch(/unpaid|not paid|overdue|late/i);
  });

  it("names the month when the results are from an earlier one", () => {
    const row = { status: "missing", discrepancy: "worth_checking", current: { count: 0, totals: [] } };
    expect(mountRow(row, { asOf: "2026-11-30" }).text()).toContain("No entry in November");
  });

  it("shows when a payment is due", () => {
    const row = {
      status: "due",
      current: { count: 0, totals: [] },
      expectations: [missing({ status: "due", due_date: "2026-12-18" })],
    };
    expect(mountRow(row).text()).toContain("Due Dec 18");
  });

  it("splits mixed currencies", () => {
    const totals = [...rsd(1200), { amount: 9.99, currency: "EUR" }];
    expect(plainText(mountRow({ current: { count: 2, totals } }))).toContain(
      "2 payments · 1,200 RSD + 9.99 EUR",
    );
  });
  it("sets figures in the number font and prose in the body font", () => {
    const recorded = mountRow();
    expect(recorded.find(".payment-summary").classes()).not.toContain("is-num");
    expect(recorded.find(".payment-line").classes()).toContain("is-num");
    const group = mountRow({ discrepancy: "worth_checking", current: { count: 2, totals: rsd(1800) } });
    expect(group.find(".payment-summary").classes()).toContain("is-num");
    expect(group.find(".payment-line").classes()).not.toContain("is-num");
    const none = mountRow({ status: "missing", current: { count: 0, totals: [] } });
    expect(none.find(".payment-summary").classes()).not.toContain("is-num");
  });
});

describe("PaymentRow: expanded", () => {
  const extra = { expense_id: 14, date: "2026-12-12", label: "sim card", amount: 450, currency: "RSD" };

  it("says the date and amount of a plain recorded payment once in the whole card", () => {
    const wrapper = mountRow({}, { expanded: true });
    const text = plainText(wrapper);
    expect(text).toBe("Internet Paid Dec 8 · 3,600 RSD History Dec 8 3,600 RSD Nov 8 3,500 RSD Create rule Never show November 1 payment · 3,600 RSD");
    expect(wrapper.find('[data-testid="detail-entries"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="detail-matched"]').exists()).toBe(false);
  });

  it("names a plain payment only when the title does not", () => {
    const own = makeExpectation({ label: "home fiber" });
    const named = mountRow({ title: "Internet", expectations: [own] }, { expanded: true });
    expect(plainText(named.find('[data-testid="detail-recorded-short"]'))).toBe("Home fiber History Dec 8 3,600 RSD Nov 8 3,500 RSD Create rule Never show");
    const same = mountRow({ expectations: [{ ...own, label: "internet" }] }, { expanded: true });
    expect(plainText(same.find('[data-testid="detail-recorded-short"]'))).toBe(
      "History Dec 8 3,600 RSD Nov 8 3,500 RSD Create rule Never show",
    );
    expect(same.find('[data-testid="suggestion-create"]').attributes("aria-label")).toBe(
      "Create rule: Internet",
    );
  });

  it("shows each entry once: matched under its expectation, an extra charge apart", () => {
    const wrapper = mountRow(
      {
        discrepancy: "different",
        current: { count: 2, totals: rsd(4050) },
        entries: [extra, makePayment().entries[0]],
      },
      { expanded: true },
    );
    expect(plainText(wrapper.find('[data-testid="detail-matched"]'))).toBe(
      "Paid Dec 8 3,600 RSD History Dec 8 3,600 RSD Nov 8 3,500 RSD Create rule Never show",
    );
    expect(plainText(wrapper.find('[data-testid="detail-entries"]'))).toBe(
      "Other entries this month Dec 12 Sim card 450 RSD",
    );
    const panel = plainText(wrapper.find(".breakdown-panel"));
    expect(panel.match(/Dec 12/g)).toHaveLength(1);
  });

  it("names the month of other entries from an earlier month", () => {
    const wrapper = mountRow(
      { discrepancy: "different", current: { count: 2, totals: rsd(4050) }, entries: [extra] },
      { expanded: true, asOf: "2026-11-30" },
    );
    expect(plainText(wrapper.find('[data-testid="detail-entries"]'))).toContain("Other entries in November");
  });

  it("gives the previous month once when it ended as it stood by the same day", () => {
    const wrapper = mountRow({}, { expanded: true });
    expect(plainText(wrapper.find('[data-testid="detail-previous"]'))).toBe("November 1 payment · 3,600 RSD");
  });

  it("separates the comparison through today from the whole month when they differ", () => {
    const wrapper = mountRow(
      {
        previous_to_date: { through: "2026-11-15", count: 2, totals: rsd(1600) },
        previous_full: { month: "2026-11", count: 3, totals: rsd(2500) },
      },
      { expanded: true },
    );
    expect(plainText(wrapper.find('[data-testid="detail-previous"]'))).toBe(
      "November By Nov 15 · 2 payments · 1,600 RSD Whole month · 3 payments · 2,500 RSD",
    );
  });

  it("does not repeat the comparison already on the collapsed line", () => {
    const row = {
      discrepancy: "worth_checking",
      current: { count: 2, totals: rsd(1800) },
      previous_to_date: { through: "2026-11-15", count: 1, totals: rsd(900) },
    };
    const equal = mountRow({ ...row, previous_full: { month: "2026-11", count: 1, totals: rsd(900) } }, {
      expanded: true,
    });
    expect(plainText(equal.find('[data-testid="detail-previous"]'))).toBe(
      "November No more payments after Nov 15",
    );
    const more = mountRow({ ...row, previous_full: { month: "2026-11", count: 2, totals: rsd(1500) } }, {
      expanded: true,
    });
    expect(plainText(more.find('[data-testid="detail-previous"]'))).toBe(
      "November Whole month · 2 payments · 1,500 RSD",
    );
    expect(plainText(more).match(/By Nov 15/g)).toHaveLength(1);
  });

  it("lists unmatched expectations with their possible matches, and those entries only there", () => {
    const candidate = { expense_id: 9, date: "2026-12-04", label: null, amount: 1600, currency: "RSD" };
    const wrapper = mountRow(
      {
        status: "missing",
        current: { count: 2, totals: rsd(2500) },
        entries: [extra, candidate],
        expectations: [
          missing(),
          missing({ suggestion_id: "calendar-13", status: "review", candidates: [candidate] }),
          missing({ suggestion_id: "calendar-15", status: "expected", due_date: "2026-12-28", amount: null }),
        ],
      },
      { expanded: true },
    );
    const unmatched = plainText(wrapper.find('[data-testid="detail-unmatched"]'));
    expect(unmatched).toContain("No entry · Dec 2 Mobile 700 RSD");
    expect(unmatched).toContain("Dec 2 · check the possible match Mobile 700 RSD");
    expect(unmatched).toContain("Possible match: Dec 4 · 1,600 RSD");
    expect(unmatched).toContain("Dec 28 Mobile any amount");
    expect(plainText(wrapper.find('[data-testid="detail-entries"]'))).toBe(
      "Other entries this month Dec 12 Sim card 450 RSD",
    );
    expect(wrapper.find('[data-testid="detail-matched"]').exists()).toBe(false);
  });

  it("keeps a missing payment short, with its actions", () => {
    const own = missing({ label: "electricity" });
    const wrapper = mountRow(
      {
        title: "Electricity",
        status: "missing",
        discrepancy: "worth_checking",
        last: own.last,
        current: { count: 0, totals: [] },
        entries: [],
        expectations: [own],
      },
      { expanded: true },
    );
    expect(plainText(wrapper)).toBe(
      "Electricity No entry this month Last paid Nov 2 · 700 RSD Expected Dec 2 700 RSD" +
        " History Nov 2 700 RSD Create rule Never show November 1 payment · 3,600 RSD",
    );
  });

  it("does not repeat the due day the collapsed line already gives", () => {
    const due = missing({ status: "due", due_date: "2026-12-18" });
    const row = { status: "due", current: { count: 0, totals: [] }, entries: [], expectations: [due] };
    const wrapper = mountRow(row, { expanded: true });
    expect(plainText(wrapper.find(".payment-summary"))).toBe("Due Dec 18");
    expect(plainText(wrapper.find('[data-testid="detail-unmatched"]'))).toContain(
      "Expected amount Mobile 700 RSD",
    );
    expect(plainText(wrapper).match(/Dec 18/g)).toHaveLength(1);
  });

  it("lets the user pick one pattern of a group", async () => {
    const wrapper = mountRow({ expectations: [missing(), makeExpectation()] }, { expanded: true });
    const actions = wrapper.findAll('[data-testid="suggestion-create"]');
    expect(actions.map((action) => action.attributes("aria-label"))).toEqual([
      "Create rule: Internet",
      "Create rule: Mobile",
    ]);
    await actions[0].trigger("click");
    expect(wrapper.emitted("open-rule")).toEqual([[makeExpectation()]]);
  });

  it("offers never to show one pattern again", async () => {
    const wrapper = mountRow({ expectations: [missing()] }, { expanded: true });
    const hide = wrapper.find('[data-testid="suggestion-hide"]');
    expect(hide.attributes("aria-label")).toBe("Never show: Mobile");
    await hide.trigger("click");
    expect(wrapper.emitted("hide")).toEqual([[missing()]]);
    await wrapper.setProps({ canHide: false });
    expect(hide.attributes("disabled")).toBeDefined();
  });

  it("shows the history of each payment", () => {
    const wrapper = mountRow(
      { expectations: [missing({ history: [] }), missing({ suggestion_id: "calendar-13" })] },
      { expanded: true },
    );
    const lists = wrapper.findAll('[data-testid="history"]').map((list) => plainText(list));
    expect(lists).toEqual(["History No entries", "History Nov 2 700 RSD"]);
  });

  it("starts a rule straight from the pencil when the row holds one payment", async () => {
    const wrapper = mountRow();
    const pencil = wrapper.find('[data-testid="rule-pencil"]');
    expect(pencil.attributes("aria-label")).toBe("Create rule: Internet");
    await pencil.trigger("click");
    expect(wrapper.emitted("open-rule")).toEqual([[makeExpectation()]]);
    expect(wrapper.emitted("toggle")).toBeUndefined();
    const several = mountRow({ expectations: [missing(), makeExpectation()] });
    expect(several.find('[data-testid="rule-pencil"]').exists()).toBe(false);
  });

  it("toggles from its header", async () => {
    const wrapper = mountRow();
    const toggle = wrapper.find(".payment-toggle");
    expect(toggle.attributes("aria-expanded")).toBe("false");
    await toggle.trigger("click");
    expect(wrapper.emitted("toggle")).toHaveLength(1);
  });
});
