import { beforeEach, describe, expect, it } from "vitest";
import { incomeDatesError, isDayEntered, isMonthEntered } from "../src/composables/dateInput.js";

beforeEach(async () => {
  await allure.epic("Expenses");
  await allure.feature("Frontend");
  await allure.story("Date inputs");
});

describe("date inputs", () => {
  it.each([["2026-05-04", true], ["", false], ["2026-05", false], ["4.5.2026", false]])(
    "day %j: %s",
    (value, entered) => expect(isDayEntered(value)).toBe(entered),
  );

  it.each([["2026-05", true], ["2026-12", true], ["", false], ["2026-13", false], ["2026-00", false], ["May 2026", false]])(
    "month %j: %s",
    (value, entered) => expect(isMonthEntered(value)).toBe(entered),
  );

  it("names the income field to fix", () => {
    expect(incomeDatesError("2026-05", "2026-05-04")).toBeNull();
    expect(incomeDatesError("", "2026-05-04")).toBe("Enter a valid month");
    expect(incomeDatesError("2026-05", "")).toBe("Enter a valid date");
  });
});
