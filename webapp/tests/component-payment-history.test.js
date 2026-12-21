import { beforeEach, describe, expect, it } from "vitest";
import { mount } from "@vue/test-utils";
import PaymentHistory from "../src/components/PaymentHistory.vue";
import { plainText, rsd } from "./_recurringFixtures.js";

beforeEach(async () => {
  await allure.epic("Recurring");
  await allure.feature("Frontend");
  await allure.story("PaymentHistory");
});

describe("PaymentHistory", () => {
  const show = (items) => plainText(mount(PaymentHistory, { props: { items } }));

  it("lists entries in the order given, with mixed currencies", () => {
    const year = new Date().getFullYear();
    const totals = [...rsd(1200), { amount: 5, currency: "EUR" }];
    expect(show([{ date: `${year}-12-08`, totals }, { date: `${year}-11-08`, totals: rsd(900) }])).toBe(
      "History Dec 8 1,200 RSD + 5 EUR Nov 8 900 RSD",
    );
  });

  it("tells an empty history from one still being worked out", () => {
    expect(show([])).toBe("History No entries");
    expect(show(null)).toBe("History updating…");
  });
});
