import { beforeEach, describe, expect, it } from "vitest";
import {
  bodyFromForm,
  effectiveAmountMode,
  formFromExpense,
  formFromProposal,
  formFromRule,
  LABEL_MAX,
  reminderLabel,
  rescale,
} from "../src/composables/ruleForm.js";
import { makePrefill, makeRule } from "./_recurringFixtures.js";

beforeEach(async () => {
  await allure.epic("Recurring");
  await allure.feature("Frontend");
  await allure.story("Rule form");
});

const proposed = (changes = {}, missing = []) => ({
  ...formFromProposal(makePrefill().proposal, missing),
  ...changes,
});

describe("rule form: prefilling", () => {
  it("leaves the type open when the server could not tell", () => {
    const form = proposed({}, ["kind"]);
    expect(form.kind).toBe("");
    expect(bodyFromForm(form)).toEqual({ errors: { kind: "Choose one" }, body: null });
  });

  it("matches a range for a payment and any amount for a supply until the user decides", () => {
    expect(effectiveAmountMode(proposed())).toBe("range");
    expect(effectiveAmountMode(proposed({ kind: "interval" }))).toBe("any");
    expect(effectiveAmountMode(proposed({ kind: "interval", amountMode: "range" }))).toBe("range");
  });

  it("describes a queued expense with a 1.20 tolerance and an open type", () => {
    const form = formFromExpense({
      date: "2026-12-08",
      amount: 3600,
      currency: "RSD",
      category_name: "Internet",
    });
    expect(form).toMatchObject({ kind: "", day: "8", low: "2400", high: "5400", intervalDays: "" });
  });

  it("restores a saved rule", () => {
    const form = formFromRule(makeRule(), "EUR");
    expect(form).toMatchObject({ kind: "interval", intervalDays: "10", amountMode: "any", currency: "RSD" });
    expect(bodyFromForm(form)).toEqual({
      errors: {},
      body: { kind: "interval", label: "Coffee", interval_days: 10, remind_offset_days: 0 },
    });
  });

  it("cuts a proposed name to the length the server accepts", () => {
    const proposal = { ...makePrefill().proposal, label: "x".repeat(LABEL_MAX + 20) };
    const form = formFromProposal(proposal);
    expect(form.label).toHaveLength(LABEL_MAX);
    expect(bodyFromForm(form).errors).toEqual({});
  });

  it("offers the fallback currency to a rule without one or any entry", () => {
    expect(formFromRule(makeRule({ last: null }), "EUR").currency).toBe("EUR");
  });
});

describe("rule form: request body", () => {
  it("rejects a name longer than the server accepts", () => {
    expect(bodyFromForm(proposed({ label: "x".repeat(LABEL_MAX) })).errors).toEqual({});
    expect(bodyFromForm(proposed({ label: "x".repeat(LABEL_MAX + 1) })).errors).toEqual({
      label: `Keep the name to ${LABEL_MAX} characters`,
    });
  });

  it("sends only calendar fields for a payment", () => {
    expect(bodyFromForm(proposed())).toEqual({
      errors: {},
      body: {
        kind: "calendar",
        label: "Internet",
        day_of_month: 8,
        every_months: 1,
        remind_offset_days: 0,
        currency: "RSD",
        amount: 3600,
        amount_low: 3000,
        amount_high: 4320,
      },
    });
  });

  it("sends only interval fields and no usual amount for a supply", () => {
    const { body } = bodyFromForm(proposed({ kind: "interval", amountMode: "range" }));
    expect(body).toEqual({
      kind: "interval",
      label: "Internet",
      interval_days: 30,
      remind_offset_days: 0,
      currency: "RSD",
      amount_low: 3000,
      amount_high: 4320,
    });
  });

  it("treats blank bounds as no limit and accepts a decimal comma", () => {
    const { errors, body } = bodyFromForm(proposed({ low: "", high: " ", amount: "9,99" }));
    expect(errors).toEqual({});
    expect(body.amount).toBe(9.99);
    expect(body).not.toHaveProperty("amount_low");
    expect(body).not.toHaveProperty("amount_high");
  });

  it.each([
    ["label", { label: "  " }],
    ["schedule", { day: "32" }],
    ["schedule", { day: "" }],
    ["schedule", { everyMonths: "0" }],
    ["schedule", { kind: "interval", intervalDays: "" }],
    ["schedule", { kind: "interval", intervalDays: "731" }],
    ["remind", { kind: "interval", intervalDays: "3", remind: -3 }],
    ["amount", { amount: "0" }],
    ["amount", { amount: "1.005" }],
    ["amount", { amount: "abc" }],
    ["amount", { amount: "5000" }],
    ["amount", { kind: "interval", amountMode: "range", low: "10", high: "5" }],
  ])("reports an invalid %s: %o", (field, changes) => {
    expect(Object.keys(bodyFromForm(proposed(changes)).errors)).toEqual([field]);
  });
});

describe("rule form: helpers", () => {
  it("keeps a bound proportional to the usual amount", () => {
    expect(rescale("3000", "3600", "4800")).toBe("4000");
    expect(rescale("3000", "3600", "")).toBe("3000");
    expect(rescale("", "3600", "4800")).toBe("");
  });

  it("names reminder offsets", () => {
    expect([-3, -1, 0, 1, 2].map(reminderLabel)).toEqual([
      "3 days before",
      "1 day before",
      "On the day",
      "1 day after",
      "2 days after",
    ]);
  });
});
