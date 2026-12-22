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
  makePaymentRule,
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
      rules: [makeRule()],
      payments: [makePayment()],
      worth_checking: [makePayment({ id: "power", title: "Electricity" })],
      next_shopping: [makeSupply()],
      also_consider: [makeSupply({ suggestion_id: "interval-60", label: "persimmons" })],
      discover_more: [makeSupply({ suggestion_id: "calendar-61", kind: "payment", label: "gym" })],
    });
    expect(titles()).toEqual([
      "My rules",
      "Suggested payments",
      "Worth checking",
      "Next shopping",
      "Also consider",
    ]);
    expect(wrapper.text()).not.toContain("Gym");
    await find("discover-toggle").trigger("click");
    expect(find("discover-more").text()).toContain("Gym");
  });

  it("hides empty sections", async () => {
    await openView({ next_shopping: [makeSupply()] });
    expect(titles()).toEqual(["Next shopping"]);
    expect(find("discover-toggle").exists()).toBe(false);
    expect(find("hidden-toggle").exists()).toBe(false);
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
  it("shows the payment as marked at once and can undo it", async () => {
    const waiting = makePaymentRule({ status: null, cycle_date: null, next_date: null, last: null });
    const settle = vi.spyOn(api, "settleCycle").mockResolvedValue({ rule: waiting });
    const unsettle = vi.spyOn(api, "unsettleCycle").mockResolvedValue({ rule: waiting });
    await openView({ rules: [makePaymentRule()] });
    // Until its refresh ends, the server does not know how the changed rule stands.
    api.fetchRecurring.mockResolvedValue(makeScreen({ rules: [waiting], refresh_pending: true }));
    await find("rule-settle").trigger("click");
    await flushPromises();
    expect(settle).toHaveBeenCalledWith(1, "2026-12-08");
    expect(find("rule-state").text()).toBe("Marked as paid");
    await find("rule-unsettle").trigger("click");
    await flushPromises();
    expect(unsettle).toHaveBeenCalledWith(1, "2026-12-08");
    expect(find("rule-state").text()).toBe("Not paid");
  });

  it("leaves the payment as it was when the mark could not be saved", async () => {
    vi.spyOn(api, "settleCycle").mockRejectedValue(httpError(500, "Server error"));
    await openView({ rules: [makePaymentRule()] });
    await find("rule-settle").trigger("click");
    await flushPromises();
    expect(find("rule-state").text()).toBe("Not paid");
    expect(find("rule-settle").attributes("disabled")).toBeUndefined();
  });

  it("cannot mark or hide anything offline", async () => {
    await openView({ rules: [makePaymentRule()], next_shopping: [makeSupply()] });
    online = false;
    window.dispatchEvent(new Event("offline"));
    await flushPromises();
    expect(find("rule-settle").attributes("disabled")).toBeDefined();
    await find("supply-toggle").trigger("click");
    expect(find("suggestion-hide").attributes("disabled")).toBeDefined();
  });
});

describe("RecurringView: hidden products", () => {
  const bag = { id: 7, label: "bag", category_name: "Household" };

  it("removes a hidden product at once and can show it again", async () => {
    const hide = vi.spyOn(api, "hideProduct").mockResolvedValue({ hidden: bag });
    const show = vi.spyOn(api, "showProduct").mockResolvedValue(null);
    await openView({ next_shopping: [makeSupply({ label: "bag" })] });
    api.fetchRecurring.mockResolvedValue(makeScreen({ hidden: [bag] }));
    await find("supply-toggle").trigger("click");
    await find("suggestion-hide").trigger("click");
    await flushPromises();
    expect(hide).toHaveBeenCalledWith("interval-52");
    expect(find("next-shopping").exists()).toBe(false);
    expect(find("hidden-toggle").text()).toBe("Hidden (1)");
    await find("hidden-toggle").trigger("click");
    expect(find("hidden-row").text()).toContain("Bag");
    api.fetchRecurring.mockResolvedValue(makeScreen());
    await find("hidden-show").trigger("click");
    await flushPromises();
    expect(show).toHaveBeenCalledWith(7);
    expect(find("hidden-toggle").exists()).toBe(false);
  });

  it("hides a suggested payment", async () => {
    const hide = vi.spyOn(api, "hideProduct").mockResolvedValue({ hidden: bag });
    await openView({ payments: [makePayment()] });
    api.fetchRecurring.mockResolvedValue(makeScreen({ hidden: [bag] }));
    await wrapper.find(".payment-toggle").trigger("click");
    await find("suggestion-hide").trigger("click");
    await flushPromises();
    expect(hide).toHaveBeenCalledWith("calendar-5");
    expect(find("payments").exists()).toBe(false);
  });

  it("keeps the product when hiding fails", async () => {
    vi.spyOn(api, "hideProduct").mockRejectedValue(httpError(500));
    await openView({ next_shopping: [makeSupply()] });
    await find("supply-toggle").trigger("click");
    await find("suggestion-hide").trigger("click");
    await flushPromises();
    expect(find("supply-row").exists()).toBe(true);
  });
});

describe("RecurringView: rules", () => {
  it("opens a new reminder for the chosen pattern", async () => {
    const prefill = vi.spyOn(api, "fetchPrefill").mockResolvedValue(makePrefill());
    const second = makeExpectation({ suggestion_id: "calendar-9", label: "second" });
    await openView({ payments: [makePayment({ expectations: [makeExpectation(), second] })] });
    await wrapper.find(".payment-toggle").trigger("click");
    await wrapper.findAll('[data-testid="suggestion-create"]')[1].trigger("click");
    await flushPromises();
    expect(prefill).toHaveBeenCalledWith({ suggestion_id: "calendar-9" });
    expect(find("rule-sheet").text()).toContain("NEW REMINDER");
  });

  it("opens the user's own rule for editing", async () => {
    const prefill = vi.spyOn(api, "fetchPrefill");
    await openView({ rules: [makeRule()] });
    await find("rule-pencil").trigger("click");
    await flushPromises();
    expect(find("rule-sheet").text()).toContain("EDIT REMINDER");
    expect(prefill).not.toHaveBeenCalled();
  });

  it("unfolds one item at a time across sections, and the pencil unfolds nothing", async () => {
    vi.spyOn(api, "fetchPrefill").mockResolvedValue(makePrefill());
    await openView({ rules: [makePaymentRule()], next_shopping: [makeSupply()] });
    await find("rule-toggle").trigger("click");
    expect(find("my-rules").find('[data-testid="history"]').exists()).toBe(true);
    expect(find("rule-sheet").exists()).toBe(false);
    await find("supply-toggle").trigger("click");
    expect(find("my-rules").find('[data-testid="history"]').exists()).toBe(false);
    expect(find("next-shopping").find('[data-testid="history"]').exists()).toBe(true);
    await find("supply-toggle").trigger("click");
    await find("next-shopping").find('[data-testid="rule-pencil"]').trigger("click");
    await flushPromises();
    expect(find("history").exists()).toBe(false);
    expect(api.fetchPrefill).toHaveBeenCalledWith({ suggestion_id: "interval-52" });
    expect(find("rule-sheet").text()).toContain("NEW REMINDER");
  });

  it("lists the rules at the top by date, the overdue first and paused ones last", async () => {
    await openView({
      rules: [
        makeRule({ id: 1, label: "Tea", paused: true, status: "paused" }),
        makePaymentRule({ id: 2, label: "Rent", status: "recorded", next_date: "2999-01-08", cycle_date: "2020-01-08", last: null }),
        makePaymentRule({ id: 3, label: "Phone", status: "expected", next_date: "2998-01-08", last: null }),
        makeRule({ id: 4, label: "Milk", status: "due", next_date: "2020-01-02" }),
        makePaymentRule({ id: 5, label: "Power", next_date: "2020-01-01" }),
        makeRule({ id: 6, label: "New", status: null, next_date: null, last: null }),
      ],
      next_shopping: [makeSupply()],
    });
    await find("rules-toggle").trigger("click");
    const names = find("my-rules").findAll(".reminder-name").map((name) => name.text());
    expect(names).toEqual(["Power", "Milk", "New", "Phone", "Rent", "Tea"]);
    expect(titles()[0]).toBe("My rules");
  });

  it("folds the rules beyond the nearest ones and unfolds them all on demand", async () => {
    const paid = (id) =>
      makePaymentRule({
        id,
        label: `Bill ${id}`,
        status: "recorded",
        cycle_date: "2020-01-01",
        next_date: `2999-01-0${id}`,
        last: { date: "2020-01-01", totals: [] },
      });
    await openView({ rules: [paid(5), paid(4), paid(3), paid(2), makePaymentRule({ id: 1, label: "Bill 1", next_date: "2020-01-01" })] });
    const names = () => find("my-rules").findAll(".reminder-name").map((name) => name.text());
    const toggle = find("rules-toggle");
    expect(names()).toEqual(["Bill 1", "Bill 2", "Bill 3"]);
    expect(toggle.text()).toBe("All rules (5)");
    expect(toggle.attributes("aria-expanded")).toBe("false");
    await toggle.trigger("click");
    expect(names()).toEqual(["Bill 1", "Bill 2", "Bill 3", "Bill 4", "Bill 5"]);
    expect(toggle.attributes("aria-expanded")).toBe("true");
    await toggle.trigger("click");
    expect(names()).toHaveLength(3);
  });

  it("has nothing to unfold when every rule is already shown", async () => {
    await openView({ rules: [makeRule(), makeRule({ id: 2, paused: true, status: "paused" })] });
    expect(find("my-rules").findAll(".reminder-name")).toHaveLength(2);
    expect(find("rules-toggle").exists()).toBe(false);
  });

  it("does not call the screen empty while there is a rule", async () => {
    await openView({ rules: [makeRule()] });
    expect(find("recurring-empty").exists()).toBe(false);
  });

  it("resumes a paused rule from its sheet", async () => {
    await openView({ rules: [makeRule({ paused: true, status: "paused" })] });
    await find("rule-pencil").trigger("click");
    await flushPromises();
    expect(find("rule-pause").text()).toBe("Resume reminder");
    expect(find("rule-delete").exists()).toBe(true);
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
