import { ref, watch } from "vue";
import { useCatalogStore } from "../stores/catalog.js";
import { isActive } from "../stores/catalog/selectors.js";
import { useCurrencyStore } from "../stores/currency.js";
import { isDayEntered } from "./dateInput.js";
import { followingDefault } from "./followingDefault.js";
import { queuedCurrency, queuedDay } from "./queuedExpense.js";
import { localIsoDay } from "./recurringFormat.js";

const pad = (n) => String(n).padStart(2, "0");
const localTime = (at) => [at.getHours(), at.getMinutes(), at.getSeconds()].map(pad).join(":");

/** The chosen day at the current local time, with the UTC offset in force on that day. */
export function expenseDatetime(day, now = new Date()) {
  const at = new Date(`${day}T${localTime(now)}`);
  const offset = at.getTimezoneOffset();
  const sign = offset <= 0 ? "+" : "-";
  const minutes = Math.abs(offset);
  // A time skipped by a clock change moves forward, so it is read back from the date.
  const time = localTime(at);
  return `${day}T${time}${sign}${pad(Math.floor(minutes / 60))}:${pad(minutes % 60)}`;
}

/** State of the expense being entered: its defaults, the picks that beat them, and the entry to queue. */
export function useExpenseDraft() {
  const catalog = useCatalogStore();
  const currencies = useCurrencyStore();

  const amount = ref("");
  const currency = ref("");
  const day = followingDefault(() => localIsoDay());
  const date = day.value;
  const categoryId = ref(null);
  const eventId = ref(null);
  const tagIds = ref([]);
  const comment = ref("");
  let categoryPicked = false;
  let eventPicked = false;
  let loaded = null;

  function applyDefaultCategory() {
    const groupId = catalog.defaultGroupId;
    if (categoryPicked || !catalog.groups.some((g) => g.id === groupId)) return;
    const inGroup = catalog.findCategoryById(categoryId.value)?.group_id === groupId;
    categoryId.value =
      catalog.defaultCategoryForGroup(groupId) ?? (inGroup ? categoryId.value : null);
  }

  function applyAutoAttachedEvent() {
    if (eventPicked) return;
    const [match] = catalog.autoAttachEventsOn(date.value || localIsoDay());
    const selectable = match && catalog.activeEventsLast().some((e) => e.id === match.id);
    eventId.value = selectable ? match.id : null;
  }

  /** Moves a date the user did not pick to the current local day, with its event. */
  function followToday() {
    if (day.follow()) applyAutoAttachedEvent();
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

  /** Shows a queued entry instead of the defaults. */
  function load(entry) {
    loaded = entry;
    amount.value = String(entry.amount);
    currency.value = queuedCurrency(entry);
    date.value = queuedDay(entry);
    categoryId.value = entry.category_id;
    eventId.value = entry.event_id ?? null;
    tagIds.value = [...(entry.tag_ids ?? [])];
    comment.value = entry.comment ?? "";
    categoryPicked = true;
    eventPicked = true;
  }

  function reset() {
    loaded = null;
    amount.value = "";
    comment.value = "";
    day.restart();
    tagIds.value = [];
    categoryPicked = false;
    eventPicked = false;
    applyDefaults();
  }

  // The form shows only active events and tags, so an inactive one cannot be unselected there.
  function correctedFields() {
    const activeTagIds = catalog.tags.map((t) => t.id);
    const sameDay = loaded.expense_datetime?.slice(0, 10) === date.value;
    return {
      event_id: isActive(catalog.findEventById(eventId.value)) ? eventId.value : null,
      tag_ids: tagIds.value.map(Number).filter((id) => activeTagIds.includes(id)),
      ...(sameDay && { expense_datetime: loaded.expense_datetime }),
    };
  }

  // Either the entry to queue or the reason it cannot be saved.
  function buildEntry() {
    followToday();
    const parsedAmount = Number.parseFloat(String(amount.value).replace(",", "."));
    if (!(parsedAmount > 0)) return { error: "Enter a valid amount" };
    if (!isDayEntered(date.value)) return { error: "Enter a valid date" };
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
        ...(loaded && correctedFields()),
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
    followToday,
    pickCategory,
    toggleEvent,
    load,
    reset,
    buildEntry,
  };
}
