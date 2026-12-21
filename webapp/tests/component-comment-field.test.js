import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import * as expensesApi from "../src/api/expenses.js";
import CommentField from "../src/components/CommentField.vue";
import { useCommentsStore } from "../src/stores/comments.js";

beforeEach(async () => {
  await allure.epic("Expenses");
  await allure.feature("Frontend");
  await allure.story("Comment suggestions");
});

const ENTRIES = [
  { text: "Groceries", score: 8, uses: 8, last_used: "2026-05-30", categories: { 1: 8 } },
  { text: "YouTube", score: 3, uses: 3, last_used: "2026-05-29", categories: { 2: 3 } },
  { text: "Bayou trip", score: 2, uses: 2, last_used: "2026-05-20", categories: { 3: 2 } },
];

let pinia;
let fetchSpy;

beforeEach(() => {
  localStorage.clear();
  pinia = createPinia();
  setActivePinia(pinia);
  fetchSpy = vi.spyOn(expensesApi, "fetchCommentVocabulary").mockResolvedValue({
    as_of: "2026-06-01",
    half_life_days: 90,
    comments: ENTRIES,
  });
});

afterEach(() => {
  vi.restoreAllMocks();
});

function mountField(props = {}) {
  return mount(
    {
      components: { CommentField },
      data: () => ({ value: props.modelValue ?? "", categoryId: props.categoryId ?? null }),
      template: '<CommentField v-model="value" :category-id="categoryId" />',
    },
    { global: { plugins: [pinia] }, attachTo: document.body },
  );
}

function options(wrapper) {
  return wrapper.findAll('[data-testid="comment-option"]').map((o) => o.text());
}

function input(wrapper) {
  return wrapper.find('[data-testid="comment-input"]');
}

describe("CommentField", () => {
  it("loads the vocabulary on focus and lists the most used comments", async () => {
    const wrapper = mountField();
    const field = input(wrapper);
    expect(field.attributes("aria-expanded")).toBe("false");
    await field.trigger("focus");
    await flushPromises();
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(options(wrapper)).toEqual(["Groceries", "YouTube", "Bayou trip"]);
    expect(field.attributes("role")).toBe("combobox");
    expect(field.attributes("aria-expanded")).toBe("true");
    const list = wrapper.find('[role="listbox"]');
    expect(field.attributes("aria-controls")).toBe(list.attributes("id"));
    wrapper.unmount();
  });

  it("puts the selected category's comments first", async () => {
    useCommentsStore().entries = ENTRIES;
    const wrapper = mountField({ categoryId: 3 });
    await input(wrapper).trigger("focus");
    expect(options(wrapper)[0]).toBe("Bayou trip");
    wrapper.unmount();
  });

  it("filters as the user types and highlights the match", async () => {
    useCommentsStore().entries = ENTRIES;
    const wrapper = mountField();
    await input(wrapper).trigger("focus");
    await input(wrapper).setValue("you");
    expect(options(wrapper)).toEqual(["YouTube", "Bayou trip"]);
    expect(wrapper.findAll("mark").map((m) => m.text())).toEqual(["You", "you"]);
    wrapper.unmount();
  });

  it("fills the field with a tapped suggestion and closes the list", async () => {
    useCommentsStore().entries = ENTRIES;
    const wrapper = mountField();
    await input(wrapper).trigger("focus");
    await wrapper.findAll('[data-testid="comment-option"]')[1].trigger("click");
    expect(wrapper.vm.value).toBe("YouTube");
    expect(input(wrapper).attributes("aria-expanded")).toBe("false");
    wrapper.unmount();
  });

  it("moves through the list with the arrow keys and picks with Enter", async () => {
    useCommentsStore().entries = ENTRIES;
    const wrapper = mountField();
    const field = input(wrapper);
    await field.trigger("focus");
    await field.trigger("keydown", { key: "ArrowDown" });
    await field.trigger("keydown", { key: "ArrowDown" });
    const active = wrapper.find('[aria-selected="true"]');
    expect(active.text()).toBe("YouTube");
    expect(field.attributes("aria-activedescendant")).toBe(active.attributes("id"));
    await field.trigger("keydown", { key: "ArrowUp" });
    await field.trigger("keydown", { key: "ArrowUp" });
    expect(wrapper.find('[aria-selected="true"]').text()).toBe("Bayou trip");
    await field.trigger("keydown", { key: "Enter" });
    expect(wrapper.vm.value).toBe("Bayou trip");
    wrapper.unmount();
  });

  it("closes on Escape without letting it reach an enclosing sheet, and reopens on ArrowDown", async () => {
    useCommentsStore().entries = ENTRIES;
    const wrapper = mountField();
    const onKey = vi.fn();
    document.addEventListener("keydown", onKey);
    const field = input(wrapper);
    await field.trigger("focus");
    await field.trigger("keydown", { key: "Escape" });
    expect(field.attributes("aria-expanded")).toBe("false");
    expect(onKey).not.toHaveBeenCalled();
    await field.trigger("keydown", { key: "ArrowDown" });
    expect(field.attributes("aria-expanded")).toBe("true");
    expect(wrapper.find('[aria-selected="true"]').text()).toBe("Groceries");
    document.removeEventListener("keydown", onKey);
    wrapper.unmount();
  });

  it("leaves Enter alone when no suggestion is highlighted", async () => {
    useCommentsStore().entries = ENTRIES;
    const wrapper = mountField({ modelValue: "gro" });
    await input(wrapper).trigger("focus");
    await input(wrapper).trigger("keydown", { key: "Enter" });
    expect(wrapper.vm.value).toBe("gro");
    wrapper.unmount();
  });

  it("closes when the field loses focus and shows nothing without a vocabulary", async () => {
    fetchSpy.mockResolvedValue({ as_of: "2026-06-01", half_life_days: 90, comments: [] });
    const wrapper = mountField();
    await input(wrapper).trigger("focus");
    await flushPromises();
    expect(input(wrapper).attributes("aria-expanded")).toBe("false");
    useCommentsStore().entries = ENTRIES;
    await flushPromises();
    expect(input(wrapper).attributes("aria-expanded")).toBe("true");
    await input(wrapper).trigger("blur");
    expect(input(wrapper).attributes("aria-expanded")).toBe("false");
    wrapper.unmount();
  });

  it("keeps the input focused when a suggestion is pressed", async () => {
    useCommentsStore().entries = ENTRIES;
    const wrapper = mountField();
    await input(wrapper).trigger("focus");
    const event = new MouseEvent("mousedown", { bubbles: true, cancelable: true });
    wrapper.find('[data-testid="comment-option"]').element.dispatchEvent(event);
    expect(event.defaultPrevented).toBe(true);
    wrapper.unmount();
  });
});
