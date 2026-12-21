import { beforeEach, describe, expect, it } from "vitest";
import { mount } from "@vue/test-utils";
import SupplyRow from "../src/components/SupplyRow.vue";
import { makeSupply, plainText, rsd } from "./_recurringFixtures.js";

beforeEach(async () => {
  await allure.epic("Recurring");
  await allure.feature("Frontend");
  await allure.story("SupplyRow");
});

const year = new Date().getFullYear();
const last = { date: `${year}-12-14`, totals: rsd(180) };

const mountRow = (item, props = {}) =>
  mount(SupplyRow, { props: { item: makeSupply({ last, history: [last], ...item }), ...props } });

describe("SupplyRow", () => {
  it("shows the last purchase, folds, and starts a rule from the pencil", async () => {
    const wrapper = mountRow();
    expect(plainText(wrapper)).toBe("Milk Dec 14 · 180 RSD");
    await wrapper.find('[data-testid="supply-toggle"]').trigger("click");
    expect(wrapper.emitted("toggle")).toHaveLength(1);
    expect(wrapper.emitted("open-rule")).toBeUndefined();
    const pencil = wrapper.find('[data-testid="rule-pencil"]');
    expect(pencil.attributes("aria-label")).toBe("Create rule: Milk");
    await pencil.trigger("click");
    expect(wrapper.emitted("open-rule")).toHaveLength(1);
  });

  it("unfolds into the history and its actions", async () => {
    const wrapper = mountRow({ label: "bag" }, { expanded: true });
    expect(plainText(wrapper.find(".breakdown-panel"))).toBe(
      "History Dec 14 180 RSD Create rule Never show",
    );
    await wrapper.find('[data-testid="suggestion-create"]').trigger("click");
    expect(wrapper.emitted("open-rule")).toHaveLength(1);
    const hide = wrapper.find('[data-testid="suggestion-hide"]');
    expect(hide.attributes("aria-label")).toBe("Never show: Bag");
    await hide.trigger("click");
    expect(wrapper.emitted("hide")).toHaveLength(1);
    await wrapper.setProps({ canHide: false });
    expect(hide.attributes("disabled")).toBeDefined();
  });

  it("sets only a date with totals in the number font", () => {
    const line = (item) => mountRow(item).find(".supply-last");
    expect(line({}).classes()).toContain("is-num");
    expect(line({ last: null }).classes()).not.toContain("is-num");
    expect(line({ last: null }).text()).toBe("No entries");
  });
});
