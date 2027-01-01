import { beforeEach, describe, expect, it } from "vitest";
import { queuedCurrency, queuedDay } from "../src/composables/queuedExpense.js";

beforeEach(async () => {
  await allure.epic("Expenses");
  await allure.feature("Frontend");
  await allure.story("Queued expense");
});

describe("queued expense", () => {
  it("has its own currency and the day it was entered for", () => {
    const entry = { currency: "EUR", expense_datetime: "2026-05-04T00:15:00+02:00" };
    expect(queuedCurrency(entry)).toBe("EUR");
    expect(queuedDay(entry)).toBe("2026-05-04");
  });

  it("is in RSD and has a plain date when an early version queued it", () => {
    const entry = { date: "2024-02-03" };
    expect(queuedCurrency(entry)).toBe("RSD");
    expect(queuedDay(entry)).toBe("2024-02-03");
  });
});
