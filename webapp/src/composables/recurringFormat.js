export function localIsoDay(date = new Date()) {
  const month = String(date.getMonth() + 1).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${String(date.getDate()).padStart(2, "0")}`;
}

// new Date("2026-12-08") is UTC midnight, which is the previous day west of Greenwich.
export function parseDay(iso) {
  const [year, month, day = 1] = iso.slice(0, 10).split("-").map(Number);
  return new Date(year, month - 1, day);
}

export function formatDay(iso, now = new Date()) {
  const date = parseDay(iso);
  const year = date.getFullYear() === now.getFullYear() ? undefined : "numeric";
  return date.toLocaleDateString(undefined, { month: "short", day: "numeric", year });
}

/** The recorded day, whatever the time zone of the device. */
export function formatRecordedDay(iso) {
  const date = parseDay(iso);
  return `${date.getDate()} ${date.toLocaleString("en", { month: "short" })}`;
}

export function formatMonth(iso) {
  return parseDay(iso).toLocaleDateString(undefined, { month: "long" });
}

// The no-break space keeps an amount and its currency on one line on a narrow screen.
export function formatMoney(amount, currency) {
  return `${Number(amount).toLocaleString(undefined, { maximumFractionDigits: 2 })}\u00a0${currency}`;
}

export function formatTotals(totals) {
  return totals.map(({ amount, currency }) => formatMoney(amount, currency)).join(" + ");
}

export function formatCount(count) {
  return `${count} payment${count === 1 ? "" : "s"}`;
}

export function formatPeriod({ count, totals }) {
  return count === 0 ? "no payments" : `${formatCount(count)} · ${formatTotals(totals)}`;
}

export function formatLast(last) {
  return last ? `${formatDay(last.date)} · ${formatTotals(last.totals)}` : "No entries";
}

export function capitalize(text) {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function formatAge(timestamp, now = Date.now()) {
  const minutes = Math.floor((now - timestamp) / 60_000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  return hours < 24 ? `${hours}h ago` : `${Math.floor(hours / 24)}d ago`;
}
