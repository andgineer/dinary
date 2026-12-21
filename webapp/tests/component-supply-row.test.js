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
    await wrapper.find('[data-testid="supply-open"]').trigger("click");
    expect(wrapper.emitted("open")).toHaveLength(1);
    expect(wrapper.emitted("hide")).toBeUndefined();
  });

  it("offers never to show the product again", async () => {
    const wrapper = mount(SupplyRow, { props: { label: "bag", last } });
    const hide = wrapper.find('[data-testid="supply-hide"]');
    expect(hide.attributes("aria-label")).toBe("Never show: Bag");
    await hide.trigger("click");
    expect(wrapper.emitted("hide")).toHaveLength(1);
    expect(wrapper.emitted("open")).toBeUndefined();
    await wrapper.setProps({ canHide: false });
    expect(hide.attributes("disabled")).toBeDefined();
  });

  it("sets only a date with totals in the number font", () => {
    const line = (props) => mount(SupplyRow, { props: { label: "Tea", ...props } }).find(".supply-last");
    expect(line({ last }).classes()).toContain("is-num");
    expect(line({}).classes()).not.toContain("is-num");
    expect(line({}).text()).toBe("No entries");
  });
});
