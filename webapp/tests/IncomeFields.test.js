import { beforeEach, describe, it, expect } from "vitest";
import { mount } from "@vue/test-utils";
import IncomeFields from "../src/components/IncomeFields.vue";

beforeEach(async () => {
  await allure.epic("Income");
  await allure.feature("Frontend");
  await allure.story("IncomeFields");
});

const FIELDS = [
  ["month", "Accounting month", "2026-05", "2026-06"],
  ["date", "Received date", "2026-05-17", "2026-06-02"],
  ["comment", "Comment", "salary", "bonus"],
];

describe("IncomeFields", () => {
  it.each(FIELDS)("shows and updates %s", async (name, label, value, changed) => {
    const wrapper = mount(IncomeFields, { props: { [name]: value } });
    const input = wrapper.find(`[aria-label="${label}"]`);
    expect(input.element.value).toBe(value);

    await input.setValue(changed);

    expect(wrapper.emitted()).toMatchObject({ [`update:${name}`]: [[changed]] });
    for (const [other] of FIELDS.filter(([field]) => field !== name)) {
      expect(wrapper.emitted(`update:${other}`)).toBeUndefined();
    }
  });
});
