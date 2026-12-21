import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  deleteRule,
  fetchPrefill,
  fetchRecurring,
  hideProduct,
  pauseRule,
  postRule,
  putRule,
  resumeRule,
  settleCycle,
  showProduct,
  unsettleCycle,
} from "../src/api/recurring.js";

beforeEach(async () => {
  await allure.epic("Recurring");
  await allure.feature("Frontend");
  await allure.story("API client");
});

let originalFetch;

beforeEach(() => {
  originalFetch = globalThis.fetch;
  globalThis.fetch = vi.fn(async () => ({
    ok: true,
    status: 200,
    headers: { get: () => null },
    json: async () => ({ answer: 1 }),
  }));
});

afterEach(() => {
  globalThis.fetch = originalFetch;
});

describe("recurring API", () => {
  it.each([
    ["fetchRecurring", () => fetchRecurring(), "/api/recurring", "GET", undefined],
    [
      "fetchPrefill",
      () => fetchPrefill({ client_expense_id: "a b" }),
      "/api/recurring/prefill?client_expense_id=a+b",
      "GET",
      undefined,
    ],
    ["postRule", () => postRule({ label: "Tea" }), "/api/recurring/rules", "POST", { label: "Tea" }],
    ["putRule", () => putRule(7, { label: "Tea" }), "/api/recurring/rules/7", "PUT", { label: "Tea" }],
    ["pauseRule", () => pauseRule(7), "/api/recurring/rules/7/pause", "POST", undefined],
    ["resumeRule", () => resumeRule(7), "/api/recurring/rules/7/resume", "POST", undefined],
    [
      "settleCycle",
      () => settleCycle(7, "2026-12-08"),
      "/api/recurring/rules/7/settled/2026-12-08",
      "PUT",
      undefined,
    ],
    [
      "unsettleCycle",
      () => unsettleCycle(7, "2026-12-08"),
      "/api/recurring/rules/7/settled/2026-12-08",
      "DELETE",
      undefined,
    ],
    [
      "hideProduct",
      () => hideProduct("interval-5"),
      "/api/recurring/hidden",
      "POST",
      { suggestion_id: "interval-5" },
    ],
    ["showProduct", () => showProduct(7), "/api/recurring/hidden/7", "DELETE", undefined],
  ])("%s sends the documented request", async (_name, call, path, method, body) => {
    expect(await call()).toEqual({ answer: 1 });
    const [url, init] = globalThis.fetch.mock.calls[0];
    expect(url).toBe(path);
    expect(init.method).toBe(method);
    expect(init.body).toBe(body === undefined ? undefined : JSON.stringify(body));
  });

  it("deleteRule accepts an empty 204", async () => {
    globalThis.fetch = vi.fn(async () => ({ ok: true, status: 204 }));
    expect(await deleteRule(7)).toBeNull();
    expect(globalThis.fetch.mock.calls[0][1].method).toBe("DELETE");
  });

  it("reports the server's message and status", async () => {
    globalThis.fetch = vi.fn(async () => ({
      ok: false,
      status: 404,
      json: async () => ({ detail: "Expense not found" }),
    }));
    await expect(fetchPrefill({ expense_id: 9 })).rejects.toMatchObject({
      status: 404,
      message: "Expense not found",
    });
  });
});
