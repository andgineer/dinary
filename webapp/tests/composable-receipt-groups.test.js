import { beforeEach, describe, expect, it } from "vitest";
import { groupByReceipt } from "../src/composables/receiptGroups.js";

beforeEach(async () => {
  await allure.epic("Review & Rules");
  await allure.feature("Frontend");
  await allure.story("receiptGroups");
});

const line = (id, receiptId, extra = {}) => ({ id, receipt_id: receiptId, ...extra });
const shape = (rows) =>
  rows.map((r) => (r.type === "single" ? r.expense.id : r.expenses.map((e) => e.id)));

describe("groupByReceipt", () => {
  it("joins neighbouring expenses of one receipt and leaves the rest alone", () => {
    const rows = groupByReceipt([
      line(1, null),
      line(2, null),
      line(3, 7),
      line(4, 7),
      line(5, 8),
      line(6, 7),
    ]);
    expect(shape(rows)).toEqual([1, 2, [3, 4], 5, 6]);
  });

  it("has no rows for no expenses", () => {
    expect(groupByReceipt([])).toEqual([]);
  });

  it("describes the receipt by its first expense and the sum of all", () => {
    const [row] = groupByReceipt([
      line(1, 7, { store: "Lidl", datetime: "2026-05-10", currency_original: "RSD", amount_original: "10.5" }),
      line(2, 7, { store_name: "other", amount_original: null }),
      line(3, 7, { amount_original: 4 }),
    ]);
    expect(row).toMatchObject({ store: "Lidl", date: "2026-05-10", currency: "RSD", total: 14.5 });
  });

  it("keeps row keys distinct when a receipt id equals an expense id", () => {
    const rows = groupByReceipt([line(7, null), line(1, 7), line(2, 7), line(3, null), line(4, 7), line(5, 7)]);
    expect(new Set(rows.map((r) => r.key)).size).toBe(rows.length);
  });
});
