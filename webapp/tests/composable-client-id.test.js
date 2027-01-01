import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { newClientId } from "../src/composables/clientId.js";

beforeEach(async () => {
  await allure.epic("Expenses");
  await allure.feature("Frontend");
  await allure.story("Client ids");
});

afterEach(() => vi.unstubAllGlobals());

describe("newClientId", () => {
  it.each([["a secure origin", crypto], ["an insecure origin", {}]])("is new every time on %s", (_name, source) => {
    vi.stubGlobal("crypto", source);
    const ids = [newClientId(), newClientId()];
    expect(ids[0]).toMatch(/^[\w-]{16,}$/);
    expect(ids[1]).not.toBe(ids[0]);
  });
});
