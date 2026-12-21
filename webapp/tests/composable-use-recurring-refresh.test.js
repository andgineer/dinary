import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import * as api from "../src/api/recurring.js";
import { RETRY_DELAYS_MS, useRecurringRefresh } from "../src/composables/useRecurringRefresh.js";
import { useRecurringStore } from "../src/stores/recurring.js";
import { makeScreen } from "./_recurringFixtures.js";

beforeEach(async () => {
  await allure.epic("Recurring");
  await allure.feature("Frontend");
  await allure.story("useRecurringRefresh");
});

let online;
let visibility;
let refresher;
let wrapper;

beforeEach(() => {
  vi.useFakeTimers({ now: new Date(2026, 11, 15, 12) });
  localStorage.clear();
  setActivePinia(createPinia());
  online = true;
  visibility = "visible";
  vi.spyOn(navigator, "onLine", "get").mockImplementation(() => online);
  vi.spyOn(document, "visibilityState", "get").mockImplementation(() => visibility);
});

afterEach(() => {
  wrapper.unmount();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

async function open() {
  wrapper = mount({
    setup() {
      refresher = useRecurringRefresh();
      return () => null;
    },
  });
  await flushPromises();
}

const total = RETRY_DELAYS_MS.reduce((sum, delay) => sum + delay, 0);

describe("useRecurringRefresh", () => {
  it("asks once when the result is complete", async () => {
    const fetch = vi.spyOn(api, "fetchRecurring").mockResolvedValue(makeScreen());
    await open();
    await vi.advanceTimersByTimeAsync(total * 2);
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("asks again while a refresh is pending, with growing pauses and a limit", async () => {
    const fetch = vi
      .spyOn(api, "fetchRecurring")
      .mockResolvedValue(makeScreen({ refresh_pending: true }));
    await open();
    await vi.advanceTimersByTimeAsync(RETRY_DELAYS_MS[0] - 1);
    expect(fetch).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(1);
    expect(fetch).toHaveBeenCalledTimes(2);
    await vi.advanceTimersByTimeAsync(total * 10);
    expect(fetch).toHaveBeenCalledTimes(1 + RETRY_DELAYS_MS.length);
  });

  it("does not repeat requests for a result that is merely stale", async () => {
    const fetch = vi.spyOn(api, "fetchRecurring").mockResolvedValue(makeScreen({ stale: true }));
    await open();
    await vi.advanceTimersByTimeAsync(total * 2);
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("stops once the pending refresh is in", async () => {
    const fetch = vi
      .spyOn(api, "fetchRecurring")
      .mockResolvedValueOnce(makeScreen({ refresh_pending: true }))
      .mockResolvedValue(makeScreen());
    await open();
    await vi.advanceTimersByTimeAsync(total * 2);
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it("reloads after a change on this device, even if the store was already dirty", async () => {
    const fetch = vi.spyOn(api, "fetchRecurring").mockResolvedValue(makeScreen({ stale: true }));
    await open();
    useRecurringStore().markDirty();
    await flushPromises();
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it("asks again when a change arrives during a request", async () => {
    let answer;
    const fetch = vi.spyOn(api, "fetchRecurring").mockReturnValueOnce(
      new Promise((resolve) => {
        answer = resolve;
      }),
    );
    fetch.mockResolvedValue(makeScreen());
    await open();
    useRecurringStore().markDirty();
    await flushPromises();
    answer(makeScreen());
    await flushPromises();
    await vi.advanceTimersByTimeAsync(total);
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it("waits offline and in the background, and catches up afterwards", async () => {
    online = false;
    const fetch = vi.spyOn(api, "fetchRecurring").mockResolvedValue(makeScreen());
    await open();
    expect(fetch).not.toHaveBeenCalled();
    visibility = "hidden";
    online = true;
    window.dispatchEvent(new Event("online"));
    await flushPromises();
    expect(fetch).not.toHaveBeenCalled();
    visibility = "visible";
    document.dispatchEvent(new Event("visibilitychange"));
    await flushPromises();
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("leaves a failure to the user, who can refresh even with a stuck offline flag", async () => {
    const fetch = vi.spyOn(api, "fetchRecurring").mockRejectedValue(new Error("down"));
    await open();
    await vi.advanceTimersByTimeAsync(total * 2);
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(refresher.failed.value).toBe(true);
    online = false;
    window.dispatchEvent(new Event("offline"));
    fetch.mockResolvedValue(makeScreen());
    await refresher.refresh();
    expect(refresher.failed.value).toBe(false);
    expect(refresher.isOnline.value).toBe(true);
  });

  it("stops when the screen is closed", async () => {
    const fetch = vi
      .spyOn(api, "fetchRecurring")
      .mockResolvedValue(makeScreen({ refresh_pending: true }));
    await open();
    wrapper.unmount();
    await vi.advanceTimersByTimeAsync(total * 2);
    expect(fetch).toHaveBeenCalledTimes(1);
  });
});
