// The server sends times without an offset in UTC, and others with their offset.
const HAS_OFFSET = /(Z|[+-]\d{2}:?\d{2})$/i;

/** A server time in epoch milliseconds, NaN when it cannot be read. */
export function parseServerTime(text) {
  const iso = text.replace(" ", "T");
  return Date.parse(HAS_OFFSET.test(iso) ? iso : `${iso}Z`);
}
