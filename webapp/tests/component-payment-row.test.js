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
    entry: null,
    ...overrides,
  });

describe("PaymentRow: collapsed", () => {
  it("shows a recorded payment with its date and amount", () => {
    expect(plainText(mountRow())).toBe("Internet Recorded Dec 8 · 3,600 RSD");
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
      "Mobile 1 payment · 900 RSD Last recorded Dec 6 By Nov 15 · 3 payments · 2,500 RSD",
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
      "Electricity No entry this month Last recorded Nov 10 · 5,200 RSD",
    );
    expect(wrapper.text()).not.toMatch(/paid|overdue|late/i);
  });

  it("names the month when the results are from an earlier one", () => {
    const row = { status: "missing", discrepancy: "worth_checking", current: { count: 0, totals: [] } };
    expect(mountRow(row, { asOf: "2026-11-30" }).text()).toContain("No entry in November");
  });

  it("shows when the user's own reminder is due", () => {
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
    expect(text.match(/Dec 8/g)).toHaveLength(1);
    expect(text).toBe("Internet Recorded Dec 8 · 3,600 RSD Make this a rule November 1 payment · 3,600 RSD");
    expect(wrapper.find('[data-testid="detail-entries"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="detail-matched"]').exists()).toBe(false);
  });

  it("names a reminder on a plain recorded payment only when the title does not", () => {
    const own = makeExpectation({ suggestion_id: null, rule_id: 4, label: "home fiber" });
    const named = mountRow({ title: "Internet", expectations: [own] }, { expanded: true });
    expect(plainText(named.find('[data-testid="detail-recorded-short"]'))).toBe("Home fiber Edit reminder");
    const same = mountRow({ expectations: [{ ...own, label: "internet" }] }, { expanded: true });
    expect(plainText(same.find('[data-testid="detail-recorded-short"]'))).toBe("Edit reminder");
    expect(same.find('[data-testid="expectation-action"]').attributes("aria-label")).toBe(
      "Edit reminder: Internet",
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
      "Recorded Dec 8 3,600 RSD Make this a rule",
    );
    expect(plainText(wrapper.find('[data-testid="detail-entries"]'))).toBe(
      "Other entries this month Dec 12 Sim card 450 RSD",
    );
    const panel = plainText(wrapper.find(".breakdown-panel"));
    expect(panel.match(/Dec 8/g)).toHaveLength(1);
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

  it("keeps a missing payment of the user's own reminder short, with its actions", () => {
    const own = missing({ suggestion_id: null, rule_id: 4, label: "electricity" });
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
      "Electricity No entry this month Last recorded Nov 2 · 700 RSD Expected Dec 2 700 RSD" +
        " Edit reminder Mark as paid November 1 payment · 3,600 RSD",
    );
  });

  it("does not repeat the due day the collapsed line already gives", () => {
    const due = missing({ suggestion_id: null, rule_id: 5, status: "due", due_date: "2026-12-18" });
    const row = { status: "due", current: { count: 0, totals: [] }, entries: [], expectations: [due] };
    const wrapper = mountRow(row, { expanded: true });
    expect(plainText(wrapper.find(".payment-summary"))).toBe("Due Dec 18");
    expect(plainText(wrapper.find('[data-testid="detail-unmatched"]'))).toContain(
      "Expected amount Mobile 700 RSD",
    );
    expect(plainText(wrapper).match(/Dec 18/g)).toHaveLength(1);
  });

  it("lets the user pick one pattern of a group", async () => {
    const own = missing({ suggestion_id: null, rule_id: 4 });
    const wrapper = mountRow({ expectations: [own, makeExpectation()] }, { expanded: true });
    const actions = wrapper.findAll('[data-testid="expectation-action"]');
    expect(actions.map((action) => action.text())).toEqual(["Make this a rule", "Edit reminder"]);
    await actions[0].trigger("click");
    expect(wrapper.emitted("open-rule")).toEqual([[makeExpectation()]]);
  });

  it("says there are no entries without claiming a last record", () => {
    const wrapper = mountRow(
      { expectations: [missing({ last: null }), missing({ suggestion_id: "calendar-13" })] },
      { expanded: true },
    );
    const lines = wrapper.findAll('[data-testid="expectation-last"]').map((line) => plainText(line));
    expect(lines).toEqual(["No entries", "Last recorded Nov 2 · 700 RSD"]);
  });

  it("names the expectation in each action for a screen reader", () => {
    const own = missing({ suggestion_id: null, rule_id: 4, label: "internet" });
    const wrapper = mountRow({ expectations: [own, missing()] }, { expanded: true });
    const labels = wrapper
      .findAll('[data-testid="expectation-action"]')
      .map((action) => action.attributes("aria-label"));
    expect(labels).toEqual(["Edit reminder: Internet", "Make this a rule: Mobile"]);
  });

  it("offers to mark only a missed payment of the user's own reminder as paid", async () => {
    const own = missing({ suggestion_id: null, rule_id: 4, label: "internet" });
    const due = missing({ suggestion_id: null, rule_id: 5, status: "due", due_date: "2026-12-16" });
    const wrapper = mountRow({ expectations: [own, due, missing()] }, { expanded: true });
    const settle = wrapper.findAll('[data-testid="expectation-settle"]');
    expect(settle).toHaveLength(1);
    expect(settle[0].text()).toBe("Mark as paid");
    expect(settle[0].attributes("aria-label")).toBe(
      "Mark as paid without an entry, stop reminding about this payment: Internet, expected Dec 2",
    );
    await settle[0].trigger("click");
    expect(wrapper.emitted("settle")).toEqual([[own]]);
  });

  it("shows a cycle marked as paid with a way to undo it", async () => {
    const settled = missing({ suggestion_id: null, rule_id: 4, label: "internet", status: "settled" });
    const wrapper = mountRow(
      { status: "settled", current: { count: 0, totals: [] }, expectations: [settled] },
      { expanded: true },
    );
    expect(plainText(wrapper.find(".payment-summary"))).toBe("Marked as paid");
    expect(plainText(wrapper.find('[data-testid="detail-unmatched"]'))).toContain("Dec 2 700 RSD");
    expect(wrapper.find('[data-testid="expectation-settle"]').exists()).toBe(false);
    const undo = wrapper.find('[data-testid="expectation-unsettle"]');
    expect(undo.attributes("aria-label")).toBe("Undo marked as paid, remind again: Internet, expected Dec 2");
    await undo.trigger("click");
    expect(wrapper.emitted("unsettle")).toEqual([[settled]]);
  });

  it("disables marking as paid while it cannot be saved", () => {
    const own = missing({ suggestion_id: null, rule_id: 4 });
    const wrapper = mountRow({ expectations: [own] }, { expanded: true, canSettle: false });
    expect(wrapper.find('[data-testid="expectation-settle"]').attributes("disabled")).toBeDefined();
  });

  it("toggles from its header", async () => {
    const wrapper = mountRow();
    const toggle = wrapper.find(".payment-toggle");
    expect(toggle.attributes("aria-expanded")).toBe("false");
    await toggle.trigger("click");
    expect(wrapper.emitted("toggle")).toHaveLength(1);
  });
});
