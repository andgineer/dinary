function toRow(expenses) {
  const [first] = expenses;
  if (expenses.length === 1) return { type: "single", key: first.id, expense: first };
  return {
    type: "group",
    key: first.id,
    store: first.store_name ?? first.store ?? first.merchant ?? null,
    total: expenses.reduce((sum, e) => sum + (Number(e.amount_original) || 0), 0),
    currency: first.currency_original ?? "",
    date: first.date ?? first.datetime ?? null,
    expenses,
  };
}

/** Rows of the expense list: neighbouring expenses of one receipt share a row. */
export function groupByReceipt(expenses) {
  const runs = [];
  for (const expense of expenses) {
    const run = runs.at(-1);
    if (expense.receipt_id && run?.[0].receipt_id === expense.receipt_id) run.push(expense);
    else runs.push([expense]);
  }
  return runs.map(toRow);
}
