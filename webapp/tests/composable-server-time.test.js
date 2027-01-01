import { beforeEach, describe, expect, it } from "vitest";
import { parseServerTime } from "../src/composables/serverTime.js";

beforeEach(async () => {
  await allure.epic("Infrastructure");
  await allure.feature("Frontend");
  await allure.story("Server times");
});

describe("parseServerTime", () => {
  it.each([
    "2026-06-01 10:00:00",
    "2026-06-01T10:00:00",
    "2026-06-01 10:00:00+00:00",
    "2026-06-01T10:00:00+00:00",
    "2026-06-01T10:00:00Z",
    "2026-06-01 12:00:00+02:00",
    "2026-06-01T05:00:00-0500",
  ])("reads %s as the same moment", (text) => {
    expect(parseServerTime(text)).toBe(Date.UTC(2026, 5, 1, 10));
  });

  it("keeps fractions of a second", () => {
    expect(parseServerTime("2026-06-01 10:00:00.250000+00:00")).toBe(Date.UTC(2026, 5, 1, 10, 0, 0, 250));
  });

  it("is NaN for text that is not a time", () => {
    expect(parseServerTime("soon")).toBeNaN();
  });
});
