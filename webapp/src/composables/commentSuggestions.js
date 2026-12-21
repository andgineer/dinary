export const SUGGESTION_LIMIT = 6;
export const DEFAULT_HALF_LIFE_DAYS = 90;

const MS_PER_DAY = 24 * 60 * 60 * 1000;
const WORD_CHAR = /[\p{L}\p{N}]/u;

export function normalizeComment(text) {
  return String(text ?? "").trim().replace(/\s+/g, " ");
}

export function commentKey(text) {
  return normalizeComment(text).toLocaleLowerCase();
}

function dayNumber(isoDay) {
  return Date.parse(`${String(isoDay).slice(0, 10)}T00:00:00Z`) / MS_PER_DAY;
}

// Scores decay exponentially, so scores taken as of one day keep their order on any
// later day; a local use only needs its weight relative to the vocabulary's day.
export function useWeight(day, asOf, halfLifeDays = DEFAULT_HALF_LIFE_DAYS) {
  const delta = dayNumber(day) - dayNumber(asOf);
  if (!Number.isFinite(delta)) return 1;
  return 2 ** (delta / halfLifeDays);
}

export function addUse(entries, { text, categoryId, day, asOf, halfLifeDays }) {
  const normalized = normalizeComment(text);
  if (!normalized) return entries;
  const usedOn = String(day).slice(0, 10);
  const weight = useWeight(usedOn, asOf, halfLifeDays);
  const key = commentKey(normalized);
  const next = entries.slice();
  const idx = next.findIndex((e) => commentKey(e.text) === key);
  const base = idx === -1
    ? { text: normalized, score: 0, uses: 0, last_used: usedOn, categories: {} }
    : next[idx];
  const categories = { ...base.categories };
  if (categoryId != null) categories[categoryId] = (categories[categoryId] ?? 0) + weight;
  const newer = usedOn >= base.last_used;
  const updated = {
    ...base,
    text: newer ? normalized : base.text,
    last_used: newer ? usedOn : base.last_used,
    score: base.score + weight,
    uses: base.uses + 1,
    categories,
  };
  if (idx === -1) next.push(updated);
  else next[idx] = updated;
  return next;
}

// 0: the query starts a word, 1: it appears inside one, -1: no match.
export function matchClass(key, query) {
  let from = 0;
  let found = -1;
  for (;;) {
    const at = key.indexOf(query, from);
    if (at === -1) return found;
    if (at === 0 || !WORD_CHAR.test(key[at - 1])) return 0;
    found = 1;
    from = at + 1;
  }
}

export function matchRange(text, query) {
  const q = commentKey(query);
  if (!q) return null;
  const lower = text.toLocaleLowerCase();
  let from = 0;
  let first = -1;
  for (;;) {
    const at = lower.indexOf(q, from);
    if (at === -1) break;
    if (first === -1) first = at;
    if (at === 0 || !WORD_CHAR.test(lower[at - 1])) return [at, at + q.length];
    from = at + 1;
  }
  return first === -1 ? null : [first, first + q.length];
}

export function rankComments(entries, { query = "", categoryId = null, limit = SUGGESTION_LIMIT } = {}) {
  const q = commentKey(query);
  const ranked = [];
  for (const entry of entries ?? []) {
    const key = commentKey(entry.text);
    if (!key || key === q) continue;
    const cls = q ? matchClass(key, q) : 0;
    if (cls === -1) continue;
    const categoryScore = categoryId != null ? (entry.categories?.[categoryId] ?? 0) : 0;
    ranked.push({ entry, cls, inCategory: categoryScore > 0, categoryScore });
  }
  ranked.sort(
    (a, b) =>
      a.cls - b.cls ||
      Number(b.inCategory) - Number(a.inCategory) ||
      b.categoryScore - a.categoryScore ||
      b.entry.score - a.entry.score ||
      a.entry.text.localeCompare(b.entry.text),
  );
  return ranked.slice(0, limit).map((r) => r.entry);
}
