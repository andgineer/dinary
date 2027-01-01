import { ref, watch } from "vue";
import { useCatalogStore } from "../stores/catalog.js";
import { useCurrencyStore } from "../stores/currency.js";

function todayIso() {
  return new Date().toISOString().slice(0, 10);
}

/** The chosen day at the current local time, with the local UTC offset. */
export function expenseDatetime(day, now = new Date()) {
  const pad = (n) => String(n).padStart(2, "0");
  const offset = now.getTimezoneOffset();
  const sign = offset <= 0 ? "+" : "-";
  const minutes = Math.abs(offset);
  const time = [now.getHours(), now.getMinutes(), now.getSeconds()].map(pad).join(":");
  return `${day}T${time}${sign}${pad(Math.floor(minutes / 60))}:${pad(minutes % 60)}`;
}

/** State of the expense being entered: its defaults, the picks that beat them, and the entry to queue. */
export function useExpenseDraft() {
  const catalog = useCatalogStore();
  const currencies = useCurrencyStore();

  const amount = ref("");
  const currency = ref("");
  const date = ref(todayIso());
  const categoryId = ref(null);
  const eventId = ref(null);
  const tagIds = ref([]);
  const comment = ref("");
  let categoryPicked = false;
  let eventPicked = false;

  function applyDefaultCategory() {
    const groupId = catalog.defaultGroupId;
    if (categoryPicked || !catalog.groups.some((g) => g.id === groupId)) return;
    const inGroup = catalog.findCategoryById(categoryId.value)?.group_id === groupId;
    categoryId.value =
      catalog.defaultCategoryForGroup(groupId) ?? (inGroup ? categoryId.value : null);
  }

  function applyAutoAttachedEvent() {
    if (eventPicked) return;
    const [match] = catalog.autoAttachEventsOn(date.value || todayIso());
    const selectable = match && catalog.activeEventsLast().some((e) => e.id === match.id);
    eventId.value = selectable ? match.id : null;
  }

  function applyDefaults() {
    applyDefaultCategory();
    applyAutoAttachedEvent();
  }

  watch(date, applyAutoAttachedEvent);

  function pickCategory(id) {
    if (!catalog.findCategoryById(id)) return;
    categoryId.value = Number(id);
    categoryPicked = true;
  }

  function toggleEvent(id) {
    eventPicked = eventId.value !== id;
    eventId.value = eventPicked ? id : null;
  }

  function reset() {
    amount.value = "";
    comment.value = "";
    date.value = todayIso();
    tagIds.value = [];
    categoryPicked = false;
    eventPicked = false;
    applyDefaults();
  }

  // Either the entry to queue or the reason it cannot be saved.
  function buildEntry() {
    const parsedAmount = Number.parseFloat(String(amount.value).replace(",", "."));
    if (!(parsedAmount > 0)) return { error: "Enter a valid amount" };
    if (!categoryId.value) return { error: "Select a category" };
    const category = catalog.findVisibleCategory(categoryId.value);
    if (!category) {
      const name = catalog.findCategoryById(categoryId.value)?.name;
      categoryId.value = null;
      return {
        error: `${name ? `"${name}"` : "The category"} is hidden now. Select another category`,
      };
    }
    return {
      entry: {
        amount: parsedAmount,
        currency: currency.value || currencies.preferredCode || "RSD",
        category_id: category.id,
        event_id: eventId.value,
        tag_ids: tagIds.value.map(Number),
        category_name: category.name,
        comment: comment.value.trim(),
        expense_datetime: expenseDatetime(date.value),
      },
    };
  }

  return {
    amount,
    currency,
    date,
    categoryId,
    eventId,
    tagIds,
    comment,
    applyDefaults,
    pickCategory,
    toggleEvent,
    reset,
    buildEntry,
  };
}
