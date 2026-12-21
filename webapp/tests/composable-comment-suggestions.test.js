import { beforeEach, describe, expect, it } from "vitest";
import {
  addUse,
  commentKey,
  matchClass,
  matchRange,
  normalizeComment,
  rankComments,
  SUGGESTION_LIMIT,
  useWeight,
} from "../src/composables/commentSuggestions.js";

beforeEach(async () => {
  await allure.epic("Expenses");
  await allure.feature("Frontend");
  await allure.story("Comment suggestions");
});

function entry(text, score, categories = {}, extra = {}) {
  return { text, score, uses: 1, last_used: "2026-05-01", categories, ...extra };
}

describe("normalizeComment / commentKey", () => {
  it("trims and collapses whitespace", () => {
    expect(normalizeComment("  coffee \t with   milk ")).toBe("coffee with milk");
  });

  it("folds case for the key", () => {
    expect(commentKey(" YouTube  Premium")).toBe("youtube premium");
  });
});

describe("useWeight", () => {
  it("is 1 on the vocabulary day and doubles each half-life later", () => {
    expect(useWeight("2026-06-01", "2026-06-01", 90)).toBe(1);
    expect(useWeight("2026-08-30", "2026-06-01", 90)).toBeCloseTo(2);
    expect(useWeight("2026-03-03", "2026-06-01", 90)).toBeCloseTo(0.5);
  });

  it("falls back to 1 without a vocabulary day", () => {
    expect(useWeight("2026-06-01", null)).toBe(1);
  });
});

describe("addUse", () => {
  const base = { asOf: "2026-06-01", halfLifeDays: 90 };

  it("adds a new comment", () => {
    const list = addUse([], { ...base, text: " gym ", categoryId: 3, day: "2026-06-01" });
    expect(list).toEqual([{ text: "gym", score: 1, uses: 1, last_used: "2026-06-01", categories: { 3: 1 } }]);
  });

  it("merges a case variant and keeps the newer spelling", () => {
    const start = [entry("Gym", 2, { 3: 2 })];
    const list = addUse(start, { ...base, text: "GYM", categoryId: 4, day: "2026-06-01" });
    expect(list).toHaveLength(1);
    expect(list[0]).toMatchObject({ text: "GYM", score: 3, uses: 2, last_used: "2026-06-01" });
    expect(list[0].categories).toEqual({ 3: 2, 4: 1 });
    expect(start[0].text).toBe("Gym");
  });

  it("keeps the spelling of a newer use when an older one is added", () => {
    const list = addUse([entry("Gym", 1)], { ...base, text: "gym", categoryId: 3, day: "2026-01-01" });
    expect(list[0].text).toBe("Gym");
    expect(list[0].last_used).toBe("2026-05-01");
  });

  it("ignores a blank comment", () => {
    const start = [entry("a", 1)];
    expect(addUse(start, { ...base, text: "   ", categoryId: 1, day: "2026-06-01" })).toBe(start);
  });
});

describe("matchClass / matchRange", () => {
  it("prefers the start of any word over a match inside a word", () => {
    expect(matchClass("monthly youtube", "you")).toBe(0);
    expect(matchClass("bayou trip", "you")).toBe(1);
    expect(matchClass("bayou you", "you")).toBe(0);
    expect(matchClass("gym", "you")).toBe(-1);
  });

  it("treats punctuation as a word boundary", () => {
    expect(matchClass("cafe/bar", "bar")).toBe(0);
  });

  it("returns the range of the best match in the original text", () => {
    expect(matchRange("Bayou YouTube", "you")).toEqual([6, 9]);
    expect(matchRange("Bayou", "you")).toEqual([2, 5]);
    expect(matchRange("Gym", "you")).toBeNull();
    expect(matchRange("Gym", "")).toBeNull();
  });
});

describe("rankComments", () => {
  it("orders by score when the field is empty and limits the list", () => {
    const entries = Array.from({ length: 10 }, (_, i) => entry(`c${i}`, i));
    const texts = rankComments(entries).map((e) => e.text);
    expect(texts).toHaveLength(SUGGESTION_LIMIT);
    expect(texts[0]).toBe("c9");
  });

  it("puts comments used with the selected category first", () => {
    const entries = [entry("popular", 10, { 1: 10 }), entry("rare here", 0.2, { 2: 0.2 })];
    expect(rankComments(entries, { categoryId: 2 }).map((e) => e.text)).toEqual(["rare here", "popular"]);
    expect(rankComments(entries).map((e) => e.text)).toEqual(["popular", "rare here"]);
  });

  it("orders comments of the selected category by their use in it", () => {
    const entries = [entry("a", 10, { 1: 9, 2: 1 }), entry("b", 3, { 2: 3 })];
    expect(rankComments(entries, { categoryId: 2 }).map((e) => e.text)).toEqual(["b", "a"]);
  });

  it("ranks word-start matches above substring matches, then by category and score", () => {
    const entries = [
      entry("mayonnaise", 50, { 2: 50 }),
      entry("YouTube", 1),
      entry("monthly youtube", 5),
    ];
    expect(rankComments(entries, { query: "YOU", categoryId: 2 }).map((e) => e.text)).toEqual([
      "monthly youtube",
      "YouTube",
    ]);
    expect(rankComments(entries, { query: "yo", categoryId: 2 }).map((e) => e.text)).toEqual([
      "monthly youtube",
      "YouTube",
      "mayonnaise",
    ]);
    expect(rankComments(entries, { query: "nn" }).map((e) => e.text)).toEqual(["mayonnaise"]);
  });

  it("matches across normalised whitespace", () => {
    expect(rankComments([entry("coffee with milk", 1)], { query: "coffee  with" })).toHaveLength(1);
  });

  it("leaves out the comment already typed in full", () => {
    const entries = [entry("Taxi", 3), entry("Taxi home", 1)];
    expect(rankComments(entries, { query: "taxi " }).map((e) => e.text)).toEqual(["Taxi home"]);
  });

  it("accepts category ids as JSON object keys", () => {
    const entries = [entry("a", 5), entry("b", 1, { "7": 1 })];
    expect(rankComments(entries, { categoryId: 7 })[0].text).toBe("b");
  });
});
