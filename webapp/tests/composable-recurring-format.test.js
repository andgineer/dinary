import { beforeEach, describe, expect, it } from "vitest";
import {
  capitalize,
  formatAge,
  formatDay,
  formatLast,
  formatPeriod,
  formatTotals,
  localIsoDay,
} from "../src/composables/recurringFormat.js";

beforeEach(async () => {
  await allure.epic("Recurring");
  await allure.feature("Frontend");
  await allure.story("Formatting");
});

const plain = (text) => text.replaceAll("\u00a0", " ");

describe("recurring format", () => {
  it("names a local day without shifting it by the time zone", () => {
    expect(formatDay("2026-12-08", new Date(2026, 5, 1))).toBe("Dec 8");
    expect(formatDay("2025-12-08", new Date(2026, 5, 1))).toBe("Dec 8, 2025");
    expect(localIsoDay(new Date(2026, 0, 5, 23, 59))).toBe("2026-01-05");
  });

  it("splits mixed currencies instead of adding them", () => {
    const totals = [
      { amount: 1200, currency: "RSD" },
      { amount: 9.99, currency: "EUR" },
    ];
    expect(plain(formatTotals(totals))).toBe("1,200 RSD + 9.99 EUR");
    expect(plain(formatPeriod({ count: 2, totals }))).toBe("2 payments · 1,200 RSD + 9.99 EUR");
  });

  it("describes periods and last entries that are empty", () => {
    expect(formatPeriod({ count: 0, totals: [] })).toBe("no payments");
    expect(formatLast(null)).toBe("No entries");
  });

  it("formats ages", () => {
    const now = 10 * 24 * 3_600_000;
    expect(formatAge(now + 5_000, now)).toBe("just now");
    expect(formatAge(now - 5 * 60_000, now)).toBe("5m ago");
    expect(formatAge(now - 3 * 3_600_000, now)).toBe("3h ago");
    expect(formatAge(now - 49 * 3_600_000, now)).toBe("2d ago");
  });

  it("capitalises only the first letter", () => {
    expect(capitalize("milk 1L")).toBe("Milk 1L");
  });
});
