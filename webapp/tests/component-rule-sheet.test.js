import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import * as api from "../src/api/recurring.js";
import RuleSheet from "../src/components/RuleSheet.vue";
import { useRecurringStore } from "../src/stores/recurring.js";
import { useToastStore } from "../src/stores/toast.js";
import { httpError, makePaymentRule, makePrefill, makeRule, makeScreen, plainText } from "./_recurringFixtures.js";

beforeEach(async () => {
  await allure.epic("Recurring");
  await allure.feature("Frontend");
  await allure.story("RuleSheet");
});

const QUERY = { client_expense_id: "client-5" };
const QUEUED = {
  query: QUERY,
  expense: { date: "2026-12-08", amount: 3600, currency: "RSD", category_name: "Internet" },
};

let pinia;
let wrapper;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date(2026, 11, 15, 12) });
  localStorage.clear();
  pinia = createPinia();
  setActivePinia(pinia);
  vi.spyOn(api, "fetchRecurring").mockResolvedValue(makeScreen());
});

afterEach(() => {
  vi.useRealTimers();
  wrapper.unmount();
  vi.restoreAllMocks();
});

async function openSheet(props) {
  wrapper = mount(RuleSheet, {
    props: { open: true, ...props },
    global: { plugins: [pinia], stubs: { Teleport: { template: "<div><slot /></div>" } } },
  });
  await flushPromises();
}

const find = (id) => wrapper.find(`[data-testid="${id}"]`);
const save = () => find("rule-save");
const choose = (id, value) => find(id).find(`input[value="${value}"]`).setValue(true);

describe("RuleSheet: create", () => {
  it("saves a prefilled payment with one confirmation", async () => {
    vi.spyOn(api, "fetchPrefill").mockResolvedValue(makePrefill());
    const post = vi.spyOn(api, "postRule").mockResolvedValue({ status: "ok", rule: makeRule() });
    await openSheet({ source: { query: QUERY } });

    expect(api.fetchPrefill).toHaveBeenCalledWith(QUERY);
    expect(plainText(find("rule-source"))).toBe("Internet · Dec 8 · 3,600 RSD");
    expect(find("rule-matches").exists()).toBe(false);
    await save().trigger("click");
    await flushPromises();

    expect(post).toHaveBeenCalledTimes(1);
    expect(post.mock.calls[0][0]).toEqual({
      client_rule_id: expect.stringMatching(/^[0-9a-f-]{36}$/),
      expense_id: 5,
      kind: "calendar",
      label: "Internet",
      day_of_month: 8,
      every_months: 1,
      remind_offset_days: 0,
      currency: "RSD",
      amount: 3600,
      amount_low: 3000,
      amount_high: 4320,
    });
    expect(useToastStore().message).toBe("Reminder saved");
    expect(wrapper.emitted("close")).toHaveLength(1);
  });

  it("lets the user change every prefilled choice", async () => {
    vi.spyOn(api, "fetchPrefill").mockResolvedValue(makePrefill());
    const post = vi.spyOn(api, "postRule").mockResolvedValue({ rule: makeRule() });
    await openSheet({ source: { query: QUERY } });
    await find("rule-label").setValue("Fibre");
    await find("rule-day").setValue("31");
    await find("rule-months").setValue("3");
    await find("rule-currency").setValue("RSD");
    await find("rule-amount").setValue("4000");
    await find("rule-low").setValue("3900");
    await find("rule-high").setValue("");
    await find("rule-remind").setValue("-3");
    await save().trigger("click");
    await flushPromises();
    const { client_rule_id: _id, ...sent } = post.mock.calls[0][0];
    expect(sent).toEqual({
      expense_id: 5,
      kind: "calendar",
      label: "Fibre",
      day_of_month: 31,
      every_months: 3,
      remind_offset_days: -3,
      currency: "RSD",
      amount: 4000,
      amount_low: 3900,
    });
  });

  it("moves an untouched range with the usual amount", async () => {
    vi.spyOn(api, "fetchPrefill").mockResolvedValue(makePrefill());
    await openSheet({ source: { query: QUERY } });
    await find("rule-amount").setValue("7200");
    expect(find("rule-low").element.value).toBe("6000");
    expect(find("rule-high").element.value).toBe("8640");
  });

  it("keeps a bound the user typed when the usual amount changes", async () => {
    vi.spyOn(api, "fetchPrefill").mockResolvedValue(makePrefill());
    await openSheet({ source: { query: QUERY } });
    await find("rule-low").setValue("3500");
    await find("rule-amount").setValue("7200");
    expect(find("rule-low").element.value).toBe("3500");
    expect(find("rule-high").element.value).toBe("8640");
  });

  it("switches to a supply of any amount without another request", async () => {
    vi.spyOn(api, "fetchPrefill").mockResolvedValue(makePrefill());
    const post = vi.spyOn(api, "postRule").mockResolvedValue({ rule: makeRule() });
    await openSheet({ source: { query: QUERY } });
    await choose("rule-kind", "interval");
    expect(find("rule-low").exists()).toBe(false);
    await save().trigger("click");
    await flushPromises();
    expect(api.fetchPrefill).toHaveBeenCalledTimes(1);
    expect(post.mock.calls[0][0]).toMatchObject({ kind: "interval", interval_days: 30 });
    expect(post.mock.calls[0][0]).not.toHaveProperty("currency");
  });

  it("asks only for what is missing", async () => {
    const prefill = makePrefill({ missing: ["kind", "interval_days"] });
    prefill.proposal.interval_days = null;
    vi.spyOn(api, "fetchPrefill").mockResolvedValue(prefill);
    const post = vi.spyOn(api, "postRule").mockResolvedValue({ rule: makeRule() });
    await openSheet({ source: { query: QUERY } });
    expect(wrapper.text()).toContain("choose one");
    expect(save().element.disabled).toBe(true);

    await choose("rule-kind", "interval");
    expect(wrapper.text()).toContain("enter the number of days");
    await save().trigger("click");
    expect(wrapper.text()).toContain("Enter 1 to 730 days");
    expect(post).not.toHaveBeenCalled();

    await find("rule-interval").setValue("7");
    await save().trigger("click");
    await flushPromises();
    expect(post.mock.calls[0][0]).toMatchObject({ label: "Internet", interval_days: 7 });
  });

  it("reuses one client_rule_id for retries and takes a new one when reopened", async () => {
    vi.spyOn(api, "fetchPrefill").mockResolvedValue(makePrefill());
    const post = vi.spyOn(api, "postRule").mockRejectedValue(new Error("No answer"));
    await openSheet({ source: { query: QUERY } });
    for (let attempt = 0; attempt < 2; attempt++) {
      await save().trigger("click");
      await flushPromises();
    }
    expect(useToastStore().message).toBe("No answer");
    expect(wrapper.emitted("close")).toBeUndefined();
    await wrapper.setProps({ open: false });
    await wrapper.setProps({ open: true });
    await flushPromises();
    await save().trigger("click");
    await flushPromises();
    const [first, second, third] = post.mock.calls.map(([body]) => body.client_rule_id);
    expect(second).toBe(first);
    expect(third).not.toBe(first);
  });

  it("starts a fresh client_rule_id when the stored rule was deleted elsewhere and keeps it for retries", async () => {
    vi.spyOn(api, "fetchPrefill").mockResolvedValue(makePrefill());
    const post = vi
      .spyOn(api, "postRule")
      .mockRejectedValueOnce(httpError(409, "client_rule_id already exists with different data"))
      .mockRejectedValueOnce(new Error("No answer"))
      .mockResolvedValueOnce({ status: "ok", rule: makeRule() });
    await openSheet({ source: { query: QUERY } });
    await save().trigger("click");
    await flushPromises();
    expect(useToastStore().message).toBe("No answer");
    await save().trigger("click");
    await flushPromises();
    const [first, fresh, retry] = post.mock.calls.map(([body]) => body.client_rule_id);
    expect(fresh).not.toBe(first);
    expect(retry).toBe(fresh);
    expect(wrapper.emitted("close")).toHaveLength(1);
  });

  it("says plainly that saving failed when a fresh client_rule_id is refused too", async () => {
    vi.spyOn(api, "fetchPrefill").mockResolvedValue(makePrefill());
    vi.spyOn(api, "postRule").mockRejectedValue(httpError(409, "client_rule_id already exists with different data"));
    await openSheet({ source: { query: QUERY } });
    await save().trigger("click");
    await flushPromises();
    expect(useToastStore().message).toBe("Couldn't save the reminder. Try again.");
  });

  it("opens the reminder the expense got elsewhere instead of creating a second one", async () => {
    vi.spyOn(api, "fetchPrefill").mockResolvedValue(makePrefill());
    const owner = httpError(409, "This expense already has a reminder");
    owner.detail = { message: "This expense already has a reminder", rule_id: 6 };
    const post = vi.spyOn(api, "postRule").mockRejectedValue(owner);
    api.fetchRecurring.mockResolvedValue(makeScreen({ rules: [makeRule({ id: 6, label: "Tea" })] }));
    const put = vi.spyOn(api, "putRule").mockResolvedValue({ rule: makeRule({ id: 6, label: "Tea" }) });
    await openSheet({ source: { query: QUERY } });
    await find("rule-label").setValue("Net");
    await save().trigger("click");
    await flushPromises();
    expect(useToastStore().message).toBe("This expense already has a reminder");
    expect(useToastStore().type).toBe("info");
    expect(wrapper.text()).toContain("EDIT REMINDER");
    expect(find("rule-label").element.value).toBe("Tea");
    await save().trigger("click");
    await flushPromises();
    expect(post).toHaveBeenCalledTimes(1);
    expect(put).toHaveBeenCalledWith(6, expect.objectContaining({ label: "Tea" }));
  });

  it("sends one request for a double tap", async () => {
    vi.spyOn(api, "fetchPrefill").mockResolvedValue(makePrefill());
    const post = vi.spyOn(api, "postRule").mockReturnValue(new Promise(() => {}));
    await openSheet({ source: { query: QUERY } });
    save().element.click();
    save().element.click();
    expect(post).toHaveBeenCalledTimes(1);
  });

  it("explains a failed prefill and retries it", async () => {
    vi.spyOn(api, "fetchPrefill").mockRejectedValueOnce(
      httpError(422, "This expense cannot start a reminder"),
    );
    await openSheet({ source: { query: QUERY } });
    expect(find("rule-load-error").text()).toContain("This expense cannot start a reminder");
    expect(save().element.disabled).toBe(true);
    api.fetchPrefill.mockResolvedValue(makePrefill());
    await find("rule-retry").trigger("click");
    await flushPromises();
    expect(find("rule-load-error").exists()).toBe(false);
    expect(save().element.disabled).toBe(false);
  });

  it("ignores a prefill that arrives for an earlier opening", async () => {
    let late;
    vi.spyOn(api, "fetchPrefill").mockReturnValueOnce(
      new Promise((resolve) => {
        late = resolve;
      }),
    );
    await openSheet({ source: { query: QUERY } });
    await wrapper.setProps({ open: false });
    await wrapper.setProps({ open: true, source: { rule: makeRule() } });
    late(makePrefill());
    await flushPromises();
    expect(find("rule-label").element.value).toBe("Coffee");
  });
});

describe("RuleSheet: queued expense", () => {
  it("opens at once but allows saving only after the sync, keeping what was entered", async () => {
    const prefill = vi.spyOn(api, "fetchPrefill").mockResolvedValue(makePrefill());
    await openSheet({ source: QUEUED, pendingSync: true });
    expect(find("rule-pending").text()).toContain("Pending sync");
    expect(prefill).not.toHaveBeenCalled();
    await find("rule-label").setValue("Fibre");
    await choose("rule-kind", "calendar");
    await find("rule-day").setValue("9");
    expect(save().element.disabled).toBe(true);

    await wrapper.setProps({ pendingSync: false });
    await flushPromises();
    expect(prefill).toHaveBeenCalledWith(QUERY);
    expect(find("rule-pending").exists()).toBe(false);
    expect(find("rule-label").element.value).toBe("Fibre");
    expect(find("rule-day").element.value).toBe("9");
    expect(save().element.disabled).toBe(false);
  });
});

describe("RuleSheet: an expense that fits another reminder", () => {
  const mobile = makePaymentRule({ label: "mobile", amount: 1480, amount_low: 986.66, amount_high: 2220 });
  const separateProposal = {
    ...makePrefill().proposal,
    label: "Mobile",
    amount: 1000,
    amount_low: 666.67,
    amount_high: 1216.55,
  };

  async function openChoice() {
    vi.spyOn(api, "fetchPrefill").mockResolvedValue(
      makePrefill({ existing_rule: mobile, separate_proposal: separateProposal }),
    );
    await openSheet({ source: { query: QUERY } });
  }

  it("asks before it opens the other reminder", async () => {
    await openChoice();
    expect(plainText(find("rule-choice"))).toContain("Mobile , usually 1,480 RSD");
    expect(find("rule-label").exists()).toBe(false);
    expect(save().exists()).toBe(false);
  });

  it("edits the other reminder when asked to", async () => {
    await openChoice();
    const put = vi.spyOn(api, "putRule").mockResolvedValue({ rule: mobile });
    await find("rule-choose-existing").trigger("click");
    expect(wrapper.text()).toContain("EDIT REMINDER");
    await save().trigger("click");
    await flushPromises();
    expect(put).toHaveBeenCalledWith(1, expect.objectContaining({ amount: 1480 }));
  });

  it("creates a separate reminder and leaves the other one in place", async () => {
    await openChoice();
    const post = vi.spyOn(api, "postRule").mockResolvedValue({ status: "ok", rule: makeRule({ id: 2 }), adjusted: [] });
    const put = vi.spyOn(api, "putRule");
    await find("rule-choose-separate").trigger("click");
    expect(wrapper.text()).toContain("NEW REMINDER");
    expect(find("rule-kind").exists()).toBe(false);
    expect(find("rule-amount-mode").exists()).toBe(false);
    await save().trigger("click");
    await flushPromises();
    expect(post).toHaveBeenCalledWith(
      expect.objectContaining({
        expense_id: 5,
        separate: true,
        kind: "calendar",
        amount: 1000,
        amount_low: 666.67,
        amount_high: 1216.55,
      }),
    );
    expect(put).not.toHaveBeenCalled();
  });

  it("needs a usual amount to tell the reminders apart", async () => {
    await openChoice();
    const post = vi.spyOn(api, "postRule");
    await find("rule-choose-separate").trigger("click");
    await find("rule-amount").setValue("");
    await save().trigger("click");
    expect(wrapper.text()).toContain("Enter the usual amount");
    expect(post).not.toHaveBeenCalled();
  });

  it("asks again each time it opens", async () => {
    await openChoice();
    await find("rule-choose-separate").trigger("click");
    await wrapper.setProps({ open: false });
    await wrapper.setProps({ open: true });
    await flushPromises();
    expect(find("rule-choice").exists()).toBe(true);
  });
});

describe("RuleSheet: edit", () => {
  it("shows which expenses the rule follows without letting them be edited", async () => {
    await openSheet({ source: { rule: makeRule() } });
    expect(plainText(find("rule-matches"))).toBe("Matches “coffee” in Drinks");
    expect(find("rule-matches").find("input").exists()).toBe(false);
  });

  it("names the category alone for a rule on expenses without a description", async () => {
    await openSheet({ source: { rule: makeRule({ matches: { name: null, category_name: "Groceries" } }) } });
    expect(plainText(find("rule-matches"))).toBe("Matches expenses without a description in Groceries");
  });

  it("leaves the line out for a cached rule that does not say what it follows", async () => {
    await openSheet({ source: { rule: makeRule({ matches: undefined }) } });
    expect(find("rule-matches").exists()).toBe(false);
  });

  it("edits the rule an expense already has", async () => {
    vi.spyOn(api, "fetchPrefill").mockResolvedValue(makePrefill({ existing_rule: makeRule() }));
    const put = vi.spyOn(api, "putRule").mockResolvedValue({ rule: makeRule() });
    await openSheet({ source: { query: QUERY } });
    expect(wrapper.text()).toContain("EDIT REMINDER");
    await find("rule-interval").setValue("12");
    await save().trigger("click");
    await flushPromises();
    expect(put).toHaveBeenCalledWith(1, {
      kind: "interval",
      label: "Coffee",
      interval_days: 12,
      remind_offset_days: 0,
    });
  });

  it("pauses and resumes without losing unsaved edits", async () => {
    vi.spyOn(api, "pauseRule").mockResolvedValue({ rule: makeRule({ paused: true }) });
    vi.spyOn(api, "resumeRule").mockResolvedValue({ rule: makeRule() });
    await openSheet({ source: { rule: makeRule() } });
    await find("rule-label").setValue("Beans");
    expect(find("rule-state").classes()).toContain("state-divider--active");
    expect(find("rule-pause").find("svg").classes().join(" ")).toMatch(/power/);
    await find("rule-pause").trigger("click");
    await flushPromises();
    expect(find("rule-state").classes()).not.toContain("state-divider--active");
    expect(find("rule-state").find('[aria-label="Paused"]').exists()).toBe(true);
    expect(find("rule-pause").find("svg").classes().join(" ")).toMatch(/power/);
    expect(find("rule-pause").text()).toBe("Resume reminder");
    expect(find("rule-label").element.value).toBe("Beans");
    await find("rule-pause").trigger("click");
    await flushPromises();
    expect(api.resumeRule).toHaveBeenCalledWith(1);
    expect(find("rule-pause").text()).toBe("Pause reminder");
    expect(wrapper.emitted("close")).toBeUndefined();
  });

  it("deletes only after a confirmation", async () => {
    const remove = vi.spyOn(api, "deleteRule").mockResolvedValue(null);
    await openSheet({ source: { rule: makeRule() } });
    await find("rule-delete").trigger("click");
    expect(remove).not.toHaveBeenCalled();
    expect(find("confirm-delete-sheet").text()).toContain("Coffee");
    await find("confirm-delete").trigger("click");
    await flushPromises();
    expect(remove).toHaveBeenCalledWith(1);
    expect(wrapper.emitted("close")).toHaveLength(1);
  });

  it("closes when the rule no longer exists", async () => {
    vi.spyOn(api, "putRule").mockRejectedValue(httpError(404, "Rule not found"));
    await useRecurringStore().load();
    await openSheet({ source: { rule: makeRule() } });
    await save().trigger("click");
    await flushPromises();
    expect(useToastStore().message).toBe("Rule not found");
    expect(wrapper.emitted("close")).toHaveLength(1);
  });
});
