import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { mount, flushPromises } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import IncomeView from "../src/views/IncomeView.vue";
import { useIncomeStore } from "../src/stores/income.js";
import { useToastStore } from "../src/stores/toast.js";
import { currencyColor } from "../src/data/currency-colors.js";

beforeEach(async () => {
  await allure.epic("Income");
  await allure.feature("Frontend");
  await allure.story("IncomeView");
});

vi.mock("../src/api/income.js", async (importOriginal) => {
  const actual = await importOriginal();
  return {
    ...actual,
    listIncomes: vi.fn(async () => ({ items: [], has_more: false })),
  };
});

vi.mock("../src/api/currencies.js", async (importOriginal) => {
  const actual = await importOriginal();
  return {
    ...actual,
    fetchCurrencies: vi.fn(async () => ({ codes: ["RSD", "EUR"], default_code: "RSD" })),
  };
});

function mockOnLine(value) {
  const ownBefore = Object.getOwnPropertyDescriptor(navigator, "onLine");
  Object.defineProperty(navigator, "onLine", { configurable: true, get: () => value });
  return () => {
    if (ownBefore) {
      Object.defineProperty(navigator, "onLine", ownBefore);
    } else {
      delete navigator.onLine;
    }
  };
}

function mountView(pinia) {
  return mount(IncomeView, { global: { plugins: [pinia] } });
}

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  localStorage.clear();
  vi.restoreAllMocks();
});

describe("IncomeView — online/offline button state", () => {
  it("enables Save and Refresh while online (regression: isOnline.value in template)", async () => {
    const pinia = createPinia();
    setActivePinia(pinia);
    const restore = mockOnLine(true);
    try {
      const income = useIncomeStore(pinia);
      vi.spyOn(income, "loadIfNeeded").mockResolvedValue();
      const wrapper = mountView(pinia);
      await flushPromises();

      expect(wrapper.find(".btn-save-income").attributes("disabled")).toBeUndefined();
      expect(wrapper.find('[aria-label="Refresh"]').attributes("disabled")).toBeUndefined();
      wrapper.unmount();
    } finally {
      restore();
    }
  });

  it("keeps Save and Refresh enabled while offline (user-initiated actions always proceed, per specs/reference/pwa-offline.md)", async () => {
    const pinia = createPinia();
    setActivePinia(pinia);
    const restore = mockOnLine(false);
    try {
      const income = useIncomeStore(pinia);
      vi.spyOn(income, "loadIfNeeded").mockResolvedValue();
      const wrapper = mountView(pinia);
      await flushPromises();

      expect(wrapper.find(".btn-save-income").attributes("disabled")).toBeUndefined();
      expect(wrapper.find('[aria-label="Refresh"]').attributes("disabled")).toBeUndefined();
      wrapper.unmount();
    } finally {
      restore();
    }
  });

  it("disables Refresh while a load is already in flight", async () => {
    const pinia = createPinia();
    setActivePinia(pinia);
    const restore = mockOnLine(true);
    try {
      const income = useIncomeStore(pinia);
      vi.spyOn(income, "loadIfNeeded").mockResolvedValue();
      const wrapper = mountView(pinia);
      await flushPromises();

      income.loading = true;
      await flushPromises();

      expect(wrapper.find('[aria-label="Refresh"]').attributes("disabled")).toBeDefined();
      wrapper.unmount();
    } finally {
      restore();
    }
  });
});

describe("IncomeView — currency pill color", () => {
  it("fills the pill with the default currency's color", async () => {
    const pinia = createPinia();
    setActivePinia(pinia);
    const income = useIncomeStore(pinia);
    vi.spyOn(income, "loadIfNeeded").mockResolvedValue();
    const wrapper = mountView(pinia);
    await flushPromises();

    const pill = wrapper.find(".currency-pill");
    expect(pill.text()).toBe("RSD");
    expect(pill.element.style.background).toBe(currencyColor("RSD"));
    wrapper.unmount();
  });
});

describe("IncomeView — just after midnight in Belgrade", () => {
  beforeEach(() => {
    vi.stubEnv("TZ", "Europe/Belgrade");
    vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-07-14T22:30:00Z") });
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllEnvs();
  });

  it("starts on the local day, and returns to it after a save", async () => {
    const pinia = createPinia();
    setActivePinia(pinia);
    const income = useIncomeStore(pinia);
    vi.spyOn(income, "loadIfNeeded").mockResolvedValue();
    vi.spyOn(income, "add").mockResolvedValue();
    const wrapper = mountView(pinia);
    await flushPromises();
    const date = wrapper.find('[aria-label="Received date"]');
    expect(date.element.value).toBe("2026-07-15");

    await date.setValue("2026-07-01");
    await wrapper.find('[aria-label="Amount"]').setValue("5");
    await wrapper.find(".btn-save-income").trigger("click");
    await flushPromises();
    expect(date.element.value).toBe("2026-07-15");
    wrapper.unmount();
  });
});

describe("IncomeView — left open past midnight in Belgrade", () => {
  beforeEach(() => {
    vi.stubEnv("TZ", "Europe/Belgrade");
    vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-07-05T21:50:00Z") });
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllEnvs();
  });

  async function mountBeforeMidnight() {
    const pinia = createPinia();
    setActivePinia(pinia);
    const income = useIncomeStore(pinia);
    vi.spyOn(income, "loadIfNeeded").mockResolvedValue();
    const add = vi.spyOn(income, "add").mockResolvedValue();
    const wrapper = mountView(pinia);
    await flushPromises();
    const field = (name) => wrapper.find(`[aria-label="${name}"]`);
    await field("Amount").setValue("5");
    const shown = () => [field("Accounting month").element.value, field("Received date").element.value];
    expect(shown()).toEqual(["2026-06", "2026-07-05"]);
    return { wrapper, add, field, shown };
  }

  const passMidnight = () => vi.setSystemTime(new Date("2026-07-05T22:10:00Z"));

  it("moves the month and the date to the new day on return", async () => {
    const { wrapper, shown } = await mountBeforeMidnight();
    passMidnight();
    document.dispatchEvent(new Event("visibilitychange"));
    await flushPromises();
    expect(shown()).toEqual(["2026-07", "2026-07-06"]);
    wrapper.unmount();
  });

  it("moves them on save without leaving", async () => {
    const { wrapper, add } = await mountBeforeMidnight();
    passMidnight();
    await wrapper.find(".btn-save-income").trigger("click");
    expect(add).toHaveBeenCalledWith(expect.objectContaining({ month: 7, income_date: "2026-07-06" }));
    wrapper.unmount();
  });

  it.each([
    ["Received date", "2026-07-01", ["2026-07", "2026-07-01"]],
    ["Accounting month", "2026-05", ["2026-05", "2026-07-06"]],
  ])("keeps a picked %s", async (label, value, expected) => {
    const { wrapper, field, shown } = await mountBeforeMidnight();
    await field(label).setValue(value);
    passMidnight();
    document.dispatchEvent(new Event("visibilitychange"));
    await flushPromises();
    expect(shown()).toEqual(expected);
    wrapper.unmount();
  });
});

describe("IncomeView — saving", () => {
  it("starts on the default currency and sends every field", async () => {
    localStorage.setItem("dinary.currency.lastUsed", "EUR");
    const pinia = createPinia();
    setActivePinia(pinia);
    const income = useIncomeStore(pinia);
    vi.spyOn(income, "loadIfNeeded").mockResolvedValue();
    const add = vi.spyOn(income, "add").mockResolvedValue();
    const restore = mockOnLine(true);
    try {
      const wrapper = mountView(pinia);
      await flushPromises();

      await wrapper.find('[aria-label="Amount"]').setValue("1500,5");
      await wrapper.find('[aria-label="Accounting month"]').setValue("2026-04");
      await wrapper.find('[aria-label="Received date"]').setValue("2026-05-05");
      await wrapper.find('[aria-label="Comment"]').setValue("salary");
      await wrapper.find(".btn-save-income").trigger("click");
      await flushPromises();

      expect(add).toHaveBeenCalledWith({
        client_income_id: expect.any(String),
        year: 2026,
        month: 4,
        income_date: "2026-05-05",
        amount_original: 1500.5,
        currency_original: "RSD",
        comment: "salary",
      });
      expect(wrapper.find('[aria-label="Amount"]').element.value).toBe("");
      expect(wrapper.find('[aria-label="Comment"]').element.value).toBe("");
      wrapper.unmount();
    } finally {
      restore();
    }
  });
});

describe("IncomeView — cleared date or month", () => {
  it.each([
    ["Received date", "", "2026-05-05", "Enter a valid date"],
    ["Accounting month", "", "2026-04", "Enter a valid month"],
    ["Accounting month", "2026-13", "2026-04", "Enter a valid month"],
  ])("refuses %s %j, keeps the draft and saves it once it is set", async (label, bad, good, message) => {
    const pinia = createPinia();
    setActivePinia(pinia);
    const income = useIncomeStore(pinia);
    vi.spyOn(income, "loadIfNeeded").mockResolvedValue();
    const add = vi.spyOn(income, "add").mockResolvedValue();
    const toast = vi.spyOn(useToastStore(pinia), "show");
    const wrapper = mountView(pinia);
    await flushPromises();
    const field = (name) => wrapper.find(`[aria-label="${name}"]`);
    await field("Amount").setValue("5");
    await field("Accounting month").setValue("2026-04");
    await field("Received date").setValue("2026-05-05");
    field(label).element.type = "text";
    await field(label).setValue(bad);
    await wrapper.find(".btn-save-income").trigger("click");
    await flushPromises();
    expect(add).not.toHaveBeenCalled();
    expect(toast).toHaveBeenCalledWith(message, "error");
    expect(field("Amount").element.value).toBe("5");

    await field(label).setValue(good);
    await wrapper.find(".btn-save-income").trigger("click");
    await flushPromises();
    expect(add).toHaveBeenCalledWith(
      expect.objectContaining({ year: 2026, month: 4, income_date: "2026-05-05", amount_original: 5 }),
    );
    wrapper.unmount();
  });
});

describe("IncomeView — repeated taps on Save", () => {
  async function mountWithAmount(add) {
    const pinia = createPinia();
    setActivePinia(pinia);
    const income = useIncomeStore(pinia);
    vi.spyOn(income, "loadIfNeeded").mockResolvedValue();
    vi.spyOn(income, "add").mockImplementation(add);
    const wrapper = mountView(pinia);
    await flushPromises();
    await wrapper.find('[aria-label="Amount"]').setValue("5");
    return wrapper;
  }

  it("sends one income while the first tap is being saved, and a later one separately", async () => {
    let finish;
    const add = vi.fn(() => new Promise((resolve) => { finish = resolve; }));
    const wrapper = await mountWithAmount(add);
    const save = wrapper.find(".btn-save-income");
    await save.trigger("click");
    await save.trigger("click");
    expect(add).toHaveBeenCalledTimes(1);

    finish();
    await flushPromises();
    await wrapper.find('[aria-label="Amount"]').setValue("7");
    await save.trigger("click");
    expect(add.mock.calls.map(([income]) => income.amount_original)).toEqual([5, 7]);
    wrapper.unmount();
  });

  it("can be saved again at once after a failed save", async () => {
    const add = vi.fn().mockRejectedValueOnce(new Error("boom")).mockResolvedValue();
    const wrapper = await mountWithAmount(add);
    const save = wrapper.find(".btn-save-income");
    await save.trigger("click");
    await flushPromises();
    await save.trigger("click");
    await flushPromises();
    expect(add).toHaveBeenCalledTimes(2);
    wrapper.unmount();
  });
});

describe("IncomeView — saving again after a lost answer", () => {
  const STORED = {
    id: 7,
    year: 2026,
    month: 5,
    income_date: "2026-05-15",
    amount: 540,
    currency: "EUR",
    amount_original: 540,
    currency_original: "EUR",
    comment: "salary",
  };
  const lostAnswer = () => new Error("The server isn't answering.");
  const conflict = () => Object.assign(new Error("already saved"), { status: 409, detail: { income: STORED } });

  let wrapper;

  beforeEach(() => {
    vi.stubEnv("TZ", "Europe/Belgrade");
    vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-07-05T21:50:00Z") });
  });

  afterEach(() => {
    wrapper.unmount();
    vi.useRealTimers();
    vi.unstubAllEnvs();
  });

  const field = (root, name) => root.find(`[aria-label="${name}"]`);
  const sheet = () => wrapper.find('[data-testid="income-edit-sheet"]');

  async function mountWithAmount(...answers) {
    const pinia = createPinia();
    setActivePinia(pinia);
    const income = useIncomeStore(pinia);
    vi.spyOn(income, "loadIfNeeded").mockResolvedValue();
    const add = vi.spyOn(income, "add");
    for (const answer of answers) add.mockImplementationOnce(answer);
    add.mockResolvedValue();
    wrapper = mount(IncomeView, {
      global: { plugins: [pinia], stubs: { teleport: true, transition: true } },
    });
    await flushPromises();
    await field(wrapper, "Amount").setValue("540");
    return { add, patch: vi.spyOn(income, "patch").mockResolvedValue() };
  }

  async function save() {
    await wrapper.find(".btn-save-income").trigger("click");
    await flushPromises();
  }

  it("sends the same income under the same id, also after midnight, and the next one under another", async () => {
    const { add } = await mountWithAmount(() => Promise.reject(lostAnswer()));
    await save();
    expect(field(wrapper, "Amount").element.value).toBe("540");
    vi.setSystemTime(new Date("2026-07-05T22:10:00Z"));
    document.dispatchEvent(new Event("visibilitychange"));
    await save();
    const [[first], [retry]] = add.mock.calls;
    expect(first).toMatchObject({ month: 6, income_date: "2026-07-05" });
    expect(retry).toEqual(first);

    expect(field(wrapper, "Received date").element.value).toBe("2026-07-06");
    await field(wrapper, "Amount").setValue("540");
    await save();
    expect(add.mock.calls[2][0].client_income_id).not.toBe(first.client_income_id);
  });

  it("offers a change to the income that was stored after all", async () => {
    const { add, patch } = await mountWithAmount(
      () => Promise.reject(lostAnswer()),
      () => Promise.reject(conflict()),
    );
    await save();
    await field(wrapper, "Amount").setValue("600");
    await field(wrapper, "Accounting month").setValue("2026-05");
    await field(wrapper, "Received date").setValue("2026-05-16");
    await save();

    expect(sheet().find('[data-testid="already-saved"]').text()).toContain("540 EUR");
    expect(field(sheet(), "Amount").element.value).toBe("600");
    expect(field(sheet(), "Received date").element.value).toBe("2026-05-16");
    expect(field(sheet(), "Comment").element.value).toBe("");
    expect(field(wrapper, "Amount").element.value).toBe("");

    await sheet().find('[data-testid="save-btn"]').trigger("click");
    await flushPromises();
    expect(patch).toHaveBeenCalledWith(7, {
      year: 2026,
      month: 5,
      income_date: "2026-05-16",
      amount_original: 600,
      currency_original: "RSD",
      comment: "",
    });
    expect(sheet().exists()).toBe(false);

    await field(wrapper, "Amount").setValue("5");
    await save();
    const ids = add.mock.calls.map(([income]) => income.client_income_id);
    expect(ids[1]).toBe(ids[0]);
    expect(ids[2]).not.toBe(ids[0]);
  });

  it("leaves the stored income alone when the offer is closed", async () => {
    const { patch } = await mountWithAmount(() => Promise.reject(conflict()));
    await save();
    await sheet().find('[aria-label="Close"]').trigger("click");
    expect(sheet().exists()).toBe(false);
    expect(patch).not.toHaveBeenCalled();
  });
});

describe("IncomeView — infinite scroll", () => {
  it("observes the sentinel again after the list changes", async () => {
    const observer = { observe: vi.fn(), disconnect: vi.fn() };
    globalThis.IntersectionObserver = vi.fn(() => observer);
    try {
      const pinia = createPinia();
      setActivePinia(pinia);
      const wrapper = mountView(pinia);
      await flushPromises();
      expect(observer.observe).toHaveBeenCalledTimes(1);

      useIncomeStore(pinia).items = [];
      await flushPromises();

      expect(observer.observe).toHaveBeenCalledTimes(2);
      wrapper.unmount();
    } finally {
      delete globalThis.IntersectionObserver;
    }
  });
});
