import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import * as api from "../src/api/recurring.js";
import { useQueueStore } from "../src/stores/queue.js";
import { useReceiptQueueStore } from "../src/stores/receiptQueue.js";
import RecurringView from "../src/views/RecurringView.vue";
import {
  EMPTY_QUEUE,
  httpError,
  makeExpectation,
  makePayment,
  makePrefill,
  makeRule,
  makeScreen,
  makeSupply,
  plainText,
} from "./_recurringFixtures.js";

beforeEach(async () => {
  await allure.epic("Recurring");
  await allure.feature("Frontend");
  await allure.story("RecurringView");
});

let pinia;
let wrapper;
let online;

beforeEach(() => {
  localStorage.clear();
  pinia = createPinia();
  setActivePinia(pinia);
  online = true;
  vi.spyOn(navigator, "onLine", "get").mockImplementation(() => online);
});

afterEach(() => {
  wrapper.unmount();
  vi.restoreAllMocks();
});

async function openView(screen) {
  if (screen) vi.spyOn(api, "fetchRecurring").mockResolvedValue(makeScreen(screen));
  wrapper = mount(RecurringView, {
    global: { plugins: [pinia], stubs: { Teleport: { template: "<div><slot /></div>" } } },
  });
  await flushPromises();
}

const find = (id) => wrapper.find(`[data-testid="${id}"]`);
const titles = () => wrapper.findAll(".section-title").map((title) => title.text());

describe("RecurringView: layout", () => {
  it("shows the sections in the agreed order and expands Discover more inline", async () => {
    await openView({
      payments: [makePayment()],
      worth_checking: [makePayment({ id: "power", title: "Electricity" })],
      next_shopping: [makeSupply()],
      also_consider: [makeSupply({ suggestion_id: "interval-60", label: "persimmons" })],
      discover_more: [makeSupply({ suggestion_id: "calendar-61", kind: "payment", label: "gym" })],
    });
    expect(titles()).toEqual(["My payments", "Worth checking", "Next shopping", "Also consider"]);
    expect(wrapper.text()).not.toContain("Gym");
    await find("discover-toggle").trigger("click");
    expect(find("discover-more").text()).toContain("Gym");
  });

  it("hides empty sections", async () => {
    await openView({ next_shopping: [makeSupply()] });
    expect(titles()).toEqual(["Next shopping"]);
    expect(find("discover-toggle").exists()).toBe(false);
    expect(find("rules-toggle").exists()).toBe(false);
  });

  it("keeps one payment expanded at a time", async () => {
    await openView({ payments: [makePayment(), makePayment({ id: "mobile", title: "Mobile" })] });
    const [first, second] = wrapper.findAll(".payment-toggle");
    await first.trigger("click");
    await second.trigger("click");
    expect(wrapper.findAll('[data-testid="detail-previous"]')).toHaveLength(1);
    expect(find("payment-mobile").find('[data-testid="detail-previous"]').exists()).toBe(true);
    await second.trigger("click");
    expect(find("detail-previous").exists()).toBe(false);
  });
});

describe("RecurringView: states", () => {
  it("explains the first run while the server works", async () => {
    await openView({ as_of: null, refreshed_at: null, stale: true, refresh_pending: true });
    expect(find("recurring-empty").text()).toContain("Looking through your expenses");
    expect(find("recurring-age").text()).toBe("updating…");
    expect(find("note-outdated").exists()).toBe(false);
  });

  it("says when the first run brought nothing", async () => {
    await openView({ as_of: null, refreshed_at: null, stale: true });
    expect(find("recurring-empty").text()).toContain("No results yet");
  });

  it("explains an empty result", async () => {
    await openView({});
    expect(find("recurring-empty").text()).toContain("Nothing recurring yet");
  });

  it("shows a placeholder before the first answer", async () => {
    vi.spyOn(api, "fetchRecurring").mockReturnValue(new Promise(() => {}));
    await openView();
    expect(wrapper.find(".skeleton-rows").exists()).toBe(true);
  });

  it("says that nothing is stored offline", async () => {
    online = false;
    const fetch = vi.spyOn(api, "fetchRecurring");
    await openView();
    expect(find("recurring-empty").text()).toContain("Offline");
    expect(fetch).not.toHaveBeenCalled();
  });

  it("reports a failed first load and recovers on refresh", async () => {
    vi.spyOn(api, "fetchRecurring").mockRejectedValueOnce(httpError(500));
    await openView();
    expect(find("recurring-empty").text()).toContain("Couldn't load");
    api.fetchRecurring.mockResolvedValue(makeScreen({ next_shopping: [makeSupply()] }));
    await wrapper.find('[aria-label="Refresh"]').trigger("click");
    await flushPromises();
    expect(find("next-shopping").exists()).toBe(true);
  });

  it("keeps cached lists after a failed refresh and says so", async () => {
    await openView({ next_shopping: [makeSupply()] });
    api.fetchRecurring.mockRejectedValue(httpError(500));
    await wrapper.find('[aria-label="Refresh"]').trigger("click");
    await flushPromises();
    expect(find("next-shopping").exists()).toBe(true);
    expect(find("note-failed").exists()).toBe(true);
  });

  it("shows the age of the results and names the day of outdated ones", async () => {
    const refreshed_at = new Date(Date.now() - 3 * 3_600_000).toISOString();
    await openView({ as_of: "2020-11-30", refreshed_at, stale: true, next_shopping: [makeSupply()] });
    expect(find("recurring-age").text()).toBe("updated 3h ago");
    expect(find("note-outdated").text()).toBe("These results are from Nov 30, 2020.");
  });

  it("says today's results could not be updated when the server's last refresh failed", async () => {
    await openView({ stale: true, next_shopping: [makeSupply()] });
    expect(find("note-outdated").text()).toBe("Couldn't update these results.");
  });

  it("adds no note to today's fresh results", async () => {
    await openView({ next_shopping: [makeSupply()] });
    expect(find("note-outdated").exists()).toBe(false);
  });

  it("flags everything that is not counted before the first suggestion", async () => {
    useQueueStore().items = [{ id: 1 }, { id: 2 }];
    useReceiptQueueStore().items = [{ id: 1 }];
    await openView({
      receipts_queue: { ...EMPTY_QUEUE, pending: 1, sleeping: 1, poisoned: 1 },
      worth_checking: [makePayment()],
    });
    expect(find("note-uncounted").text()).toBe(
      "Not counted yet: 2 expenses waiting to sync, 1 receipt waiting to sync, 2 receipts still processing, 1 receipt failed, see Review.",
    );
    const html = wrapper.html();
    expect(html.indexOf("note-uncounted")).toBeLessThan(html.indexOf("worth-checking"));
  });
});

describe("RecurringView: a missed payment marked as paid", () => {
  const own = () =>
    makeExpectation({ suggestion_id: null, rule_id: 1, status: "missing", entry: null, due_date: "2026-12-08" });
  const missedRow = () =>
    makePayment({
      status: "missing",
      discrepancy: "worth_checking",
      current: { count: 0, totals: [] },
      entries: [],
      expectations: [own()],
    });
  const rule = makeRule({ kind: "calendar", day_of_month: 8, interval_days: null });

  it("moves the payment out of Worth checking at once and can undo it", async () => {
    const settle = vi.spyOn(api, "settleCycle").mockResolvedValue({ rule });
    const unsettle = vi.spyOn(api, "unsettleCycle").mockResolvedValue({ rule });
    await openView({ worth_checking: [missedRow()], rules: [rule] });
    // Until its refresh ends, the server still sends the lists from before the change.
    api.fetchRecurring.mockResolvedValue(
      makeScreen({ worth_checking: [missedRow()], rules: [rule], refresh_pending: true }),
    );
    await wrapper.find(".payment-toggle").trigger("click");
    await find("expectation-settle").trigger("click");
    await flushPromises();
    expect(settle).toHaveBeenCalledWith(1, "2026-12-08");
    expect(titles()).toEqual(["My payments"]);
    await find("expectation-unsettle").trigger("click");
    await flushPromises();
    expect(unsettle).toHaveBeenCalledWith(1, "2026-12-08");
    expect(titles()).toEqual(["Worth checking"]);
  });

  it("says so when the mark could not be saved", async () => {
    vi.spyOn(api, "settleCycle").mockRejectedValue(httpError(500, "Server error"));
    await openView({ worth_checking: [missedRow()], rules: [rule] });
    await wrapper.find(".payment-toggle").trigger("click");
    await find("expectation-settle").trigger("click");
    await flushPromises();
    expect(titles()).toEqual(["Worth checking"]);
    expect(find("expectation-settle").attributes("disabled")).toBeUndefined();
  });

  it("cannot mark a payment as paid offline", async () => {
    await openView({ worth_checking: [missedRow()], rules: [rule] });
    online = false;
    window.dispatchEvent(new Event("offline"));
    await wrapper.find(".payment-toggle").trigger("click");
    expect(find("expectation-settle").attributes("disabled")).toBeDefined();
  });
});

describe("RecurringView: rules", () => {
  it("opens a new reminder for the chosen pattern", async () => {
    const prefill = vi.spyOn(api, "fetchPrefill").mockResolvedValue(makePrefill());
    const second = makeExpectation({ suggestion_id: "calendar-9", label: "second" });
    await openView({ payments: [makePayment({ expectations: [makeExpectation(), second] })] });
    await wrapper.find(".payment-toggle").trigger("click");
    await wrapper.findAll('[data-testid="expectation-action"]')[1].trigger("click");
    await flushPromises();
    expect(prefill).toHaveBeenCalledWith({ suggestion_id: "calendar-9" });
    expect(find("rule-sheet").text()).toContain("NEW REMINDER");
  });

  it("opens the user's own rule for editing", async () => {
    const prefill = vi.spyOn(api, "fetchPrefill");
    await openView({
      next_shopping: [makeSupply({ suggestion_id: null, rule_id: 1, label: "Coffee" })],
      rules: [makeRule()],
    });
    await find("supply-row").trigger("click");
    await flushPromises();
    expect(find("rule-sheet").text()).toContain("EDIT REMINDER");
    expect(prefill).not.toHaveBeenCalled();
  });

  it("ignores a row whose rule is already gone", async () => {
    await openView({ next_shopping: [makeSupply({ suggestion_id: null, rule_id: 1 })] });
    await find("supply-row").trigger("click");
    expect(find("rule-sheet").exists()).toBe(false);
  });

  it("keeps paused rules reachable", async () => {
    await openView({
      rules: [makeRule(), makeRule({ id: 2, label: "Tea", paused: true, status: "paused" })],
    });
    await find("rules-toggle").trigger("click");
    expect(find("rules-active").text()).toContain("Coffee");
    expect(find("rules-active").text()).not.toContain("Tea");
    await find("rules-paused").find("button").trigger("click");
    await flushPromises();
    expect(find("rule-pause").text()).toBe("Resume reminder");
    expect(find("rule-delete").exists()).toBe(true);
  });

  it("shows a rule waiting for a refresh as updating and one without expenses as having none", async () => {
    await openView({
      stale: true,
      rules: [
        makeRule({ status: null, next_date: null, last: null }),
        makeRule({ id: 2, label: "Tea", status: "due", next_date: "2026-12-15", last: null }),
      ],
    });
    await find("rules-toggle").trigger("click");
    const rows = find("rules-active").findAll('[data-testid="supply-row"]').map((row) => plainText(row));
    expect(rows[0]).toContain("Coffee updating…");
    expect(rows[1]).toContain("Tea No entries");
  });

  it("names a reminder date by whether it has passed", async () => {
    await openView({
      rules: [
        makeRule({ status: "missing", next_date: "2026-12-10" }),
        makeRule({ id: 2, label: "Tea", status: "due", next_date: "2026-12-15" }),
        makeRule({ id: 3, label: "Rent", status: "expected", next_date: "2027-01-05" }),
      ],
    });
    await find("rules-toggle").trigger("click");
    const rows = find("rules-active").findAll('[data-testid="supply-row"]').map((row) => plainText(row));
    expect(rows[0]).toContain("Expected Dec 10");
    expect(rows[1]).toContain("Due Dec 15");
    expect(rows[2]).toContain("Next Jan 5");
  });

  it("uses no scores, intervals or model words on the list", async () => {
    await openView({
      payments: [makePayment()],
      next_shopping: [makeSupply()],
      rules: [makeRule()],
    });
    expect(plainText(wrapper)).not.toMatch(/score|every \d|confidence|interval|probab/i);
  });
});
