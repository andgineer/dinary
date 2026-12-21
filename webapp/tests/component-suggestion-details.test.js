import { beforeEach, describe, expect, it } from "vitest";
import { mount } from "@vue/test-utils";
import SuggestionDetails from "../src/components/SuggestionDetails.vue";
import { plainText, rsd } from "./_recurringFixtures.js";

beforeEach(async () => {
  await allure.epic("Recurring");
  await allure.feature("Frontend");
  await allure.story("SuggestionDetails");
});

describe("SuggestionDetails", () => {
  it("shows the history with both actions", async () => {
    const history = [{ date: `${new Date().getFullYear()}-12-08`, totals: rsd(900) }];
    const wrapper = mount(SuggestionDetails, { props: { label: "gym", history } });
    expect(plainText(wrapper)).toBe("History Dec 8 900 RSD Create rule Never show");
    await wrapper.find('[data-testid="suggestion-create"]').trigger("click");
    await wrapper.find('[data-testid="suggestion-hide"]').trigger("click");
    expect(wrapper.emitted("create")).toHaveLength(1);
    expect(wrapper.emitted("hide")).toHaveLength(1);
  });
});
