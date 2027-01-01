// Entries queued by early versions have a plain date and no currency; they are sent as RSD.

export function queuedCurrency(entry) {
  return entry.currency || "RSD";
}

export function queuedDay(entry) {
  return (entry.expense_datetime ?? entry.date).slice(0, 10);
}
