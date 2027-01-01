import { beforeEach, describe, expect, it, vi } from "vitest";
import { mount } from "@vue/test-utils";
import { followingDefault, onReturnToApp } from "../src/composables/followingDefault.js";

beforeEach(async () => {
  await allure.epic("Expenses");
  await allure.feature("Frontend");
  await allure.story("Form defaults");
});

describe("followingDefault", () => {
  it("follows the default until a value is picked, and again after a restart", () => {
    let current = "a";
    const field = followingDefault(() => current);
    expect(field.follow()).toBe(false);
    current = "b";
    expect(field.follow()).toBe(true);
    expect(field.value.value).toBe("b");

    field.value.value = "b";
    current = "c";
    expect(field.follow()).toBe(false);
    expect(field.value.value).toBe("b");

    field.restart();
    expect(field.value.value).toBe("c");

    field.hold();
    current = "d";
    expect(field.follow()).toBe(false);
    expect(field.value.value).toBe("c");
  });
});

describe("onReturnToApp", () => {
  it("calls back on a return while the component is mounted", () => {
    const callback = vi.fn();
    const wrapper = mount({ setup: () => onReturnToApp(callback), template: "<div />" });
    document.dispatchEvent(new Event("visibilitychange"));
    window.dispatchEvent(new Event("focus"));
    expect(callback).toHaveBeenCalledTimes(2);

    wrapper.unmount();
    document.dispatchEvent(new Event("visibilitychange"));
    window.dispatchEvent(new Event("focus"));
    expect(callback).toHaveBeenCalledTimes(2);
  });
});
