import { beforeEach, describe, expect, it } from "vitest";
import { mount } from "@vue/test-utils";
import SupplyRow from "../src/components/SupplyRow.vue";
import { plainText, rsd } from "./_recurringFixtures.js";

beforeEach(async () => {
  await allure.epic("Recurring");
  await allure.feature("Frontend");
  await allure.story("SupplyRow");
});

const year = new Date().getFullYear();
const last = { date: `${year}-12-14`, totals: rsd(180) };

describe("SupplyRow", () => {
  it("shows the last purchase and opens the sheet", async () => {
    const wrapper = mount(SupplyRow, { props: { label: "milk", last } });
    expect(plainText(wrapper)).toBe("Milk Dec 14 · 180 RSD Make this a rule");
    await wrapper.trigger("click");
    expect(wrapper.emitted("open")).toHaveLength(1);
  });

  it("offers editing and the due date for the user's own reminder", () => {
    const wrapper = mount(SupplyRow, {
      props: { label: "Coffee", last, dueDate: `${year}-12-15`, hasRule: true },
    });
    expect(plainText(wrapper)).toBe("Coffee Dec 14 · 180 RSD Due Dec 15 Edit reminder");
  });

  it("tells a rule without entries from one still being worked out", () => {
    expect(mount(SupplyRow, { props: { label: "Tea" } }).text()).toContain("No entries");
    expect(mount(SupplyRow, { props: { label: "Tea", updating: true } }).text()).toContain("updating…");
  });

  it("sets only a date with totals in the number font", () => {
    const line = (props) => mount(SupplyRow, { props: { label: "Tea", ...props } }).find(".supply-last");
    expect(line({ last }).classes()).toContain("is-num");
    expect(line({}).classes()).not.toContain("is-num");
    expect(line({ last, updating: true }).classes()).not.toContain("is-num");
  });
});
