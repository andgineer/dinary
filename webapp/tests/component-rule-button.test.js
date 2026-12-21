import { beforeEach, describe, expect, it } from "vitest";
import { mount } from "@vue/test-utils";
import RuleButton from "../src/components/RuleButton.vue";

beforeEach(async () => {
  await allure.epic("Recurring");
  await allure.feature("Frontend");
  await allure.story("RuleButton");
});

describe("RuleButton", () => {
  it("names what it opens", async () => {
    const wrapper = mount(RuleButton, { props: { label: "Edit rule: Rent" } });
    expect(wrapper.attributes("aria-label")).toBe("Edit rule: Rent");
    await wrapper.trigger("click");
    expect(wrapper.emitted("open")).toHaveLength(1);
  });
});
