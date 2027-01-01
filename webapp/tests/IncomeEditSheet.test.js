import { describe, it, expect, beforeEach, vi } from "vitest";
import { mount } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import IncomeEditSheet from "../src/components/IncomeEditSheet.vue";
import { useIncomeStore } from "../src/stores/income.js";
import { useCurrencyStore } from "../src/stores/currency.js";
import { useToastStore } from "../src/stores/toast.js";
import { currencyColor } from "../src/data/currency-colors.js";

beforeEach(async () => {
  await allure.epic("Income");
  await allure.feature("Frontend");
  await allure.story("IncomeEditSheet");
});

const TELEPORT_STUB = { props: ["to"], template: "<div><slot /></div>" };

const INCOME = {
  id: 7,
  year: 2026,
  month: 5,
  amount_original: 1000,
  currency_original: "USD",
  income_date: "2026-05-17",
  comment: "",
};

function mountSheet(props = {}) {
  const pinia = createPinia();
  setActivePinia(pinia);
  const currency = useCurrencyStore(pinia);
  currency.codes = ["EUR", "RSD", "USD"];
  return mount(IncomeEditSheet, {
    props: { open: true, income: INCOME, ...props },
    global: { plugins: [pinia], stubs: { Teleport: TELEPORT_STUB } },
  });
}

describe("IncomeEditSheet — currency pill color", () => {
  it("fills the pill with the income's currency color", () => {
    const wrapper = mountSheet();
    const pill = wrapper.find(".currency-pill");
    expect(pill.text()).toBe("USD");
    expect(pill.element.style.background).toBe(currencyColor("USD"));
  });

  it("recolors the pill when another currency is picked", async () => {
    const wrapper = mountSheet();
    const pill = wrapper.find(".currency-pill");
    await pill.trigger("click");
    const eurChip = wrapper.findAll(".currency-chip").find((c) => c.text() === "EUR");
    await eurChip.trigger("click");
    expect(pill.text()).toBe("EUR");
    expect(pill.element.style.background).toBe(currencyColor("EUR"));
  });
});

describe("IncomeEditSheet — fields", () => {
  it("starts from the saved income and saves what was changed", async () => {
    const wrapper = mountSheet();
    const patch = vi.spyOn(useIncomeStore(), "patch").mockResolvedValue();
    const field = (label) => wrapper.find(`[aria-label="${label}"]`);
    expect(field("Amount").element.value).toBe("1000");
    expect(field("Accounting month").element.value).toBe("2026-05");
    expect(field("Received date").element.value).toBe("2026-05-17");

    await field("Amount").setValue("1200");
    await field("Accounting month").setValue("2026-04");
    await field("Comment").setValue("bonus");
    await wrapper.find('[data-testid="save-btn"]').trigger("click");

    expect(patch).toHaveBeenCalledWith(7, {
      year: 2026,
      month: 4,
      amount_original: 1200,
      currency_original: "USD",
      income_date: "2026-05-17",
      comment: "bonus",
    });
  });
  it.each([
    ["Received date", "Enter a valid date"],
    ["Accounting month", "Enter a valid month"],
  ])("refuses a cleared %s", async (label, message) => {
    const wrapper = mountSheet();
    const patch = vi.spyOn(useIncomeStore(), "patch").mockResolvedValue();
    const toast = vi.spyOn(useToastStore(), "show");
    await wrapper.find(`[aria-label="${label}"]`).setValue("");
    await wrapper.find('[data-testid="save-btn"]').trigger("click");
    expect(patch).not.toHaveBeenCalled();
    expect(toast).toHaveBeenCalledWith(message, "error");
    expect(wrapper.emitted("close")).toBeUndefined();
  });

  it("clears the saved comment", async () => {
    const wrapper = mountSheet({ income: { ...INCOME, comment: "salary" } });
    const patch = vi.spyOn(useIncomeStore(), "patch").mockResolvedValue();
    await wrapper.find('[aria-label="Comment"]').setValue("");
    await wrapper.find('[data-testid="save-btn"]').trigger("click");
    expect(patch).toHaveBeenCalledWith(7, expect.objectContaining({ comment: "" }));
  });
});
