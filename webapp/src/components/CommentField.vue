<script setup>
import { computed, nextTick, onBeforeUnmount, ref, useId, watch } from "vue";
import { History } from "@lucide/vue";
import { useCommentsStore } from "../stores/comments.js";
import { matchRange, rankComments } from "../composables/commentSuggestions.js";

const props = defineProps({
  modelValue: { type: String, default: "" },
  categoryId: { type: [Number, String], default: null },
  inputId: { type: String, default: undefined },
  testid: { type: String, default: "comment-input" },
});
const emit = defineEmits(["update:modelValue"]);

// Room for the keyboard Save bar that floats just above the soft keyboard.
const KEYBOARD_BAR_PX = 64;
// iOS finishes sliding the keyboard in roughly this long after focus.
const KEYBOARD_SETTLE_MS = 350;

const comments = useCommentsStore();
const listId = `comment-suggestions-${useId()}`;
const root = ref(null);
const input = ref(null);
const focused = ref(false);
const dismissed = ref(false);
const activeIndex = ref(-1);
let revealTimer = null;

const suggestions = computed(() =>
  rankComments(comments.entries, {
    query: props.modelValue,
    categoryId: props.categoryId === "" || props.categoryId == null ? null : Number(props.categoryId),
  }),
);
const open = computed(() => focused.value && !dismissed.value && suggestions.value.length > 0);
const activeId = computed(() =>
  open.value && activeIndex.value >= 0 ? `${listId}-${activeIndex.value}` : undefined,
);

watch(suggestions, () => {
  activeIndex.value = -1;
});

function parts(text) {
  const range = matchRange(text, props.modelValue);
  if (!range) return [text, "", ""];
  return [text.slice(0, range[0]), text.slice(range[0], range[1]), text.slice(range[1])];
}

function revealList() {
  clearTimeout(revealTimer);
  revealTimer = setTimeout(() => {
    const vv = window.visualViewport;
    const el = root.value;
    if (!vv || !el || !open.value) return;
    const visibleBottom = vv.offsetTop + vv.height - KEYBOARD_BAR_PX;
    if (el.getBoundingClientRect().bottom > visibleBottom) {
      el.scrollIntoView?.({ block: "start", behavior: "smooth" });
    }
  }, KEYBOARD_SETTLE_MS);
}

function onFocus() {
  focused.value = true;
  dismissed.value = false;
  comments.loadIfNeeded().catch(() => {});
  revealList();
}

function onBlur() {
  focused.value = false;
  activeIndex.value = -1;
}

function onInput(event) {
  dismissed.value = false;
  emit("update:modelValue", event.target.value);
}

function pick(entry) {
  emit("update:modelValue", entry.text);
  dismissed.value = true;
  activeIndex.value = -1;
  void nextTick(() => input.value?.focus());
}

function move(step) {
  if (!open.value) {
    dismissed.value = false;
    if (suggestions.value.length === 0) return;
    activeIndex.value = step > 0 ? 0 : suggestions.value.length - 1;
    return;
  }
  const n = suggestions.value.length;
  activeIndex.value = activeIndex.value < 0 && step < 0 ? n - 1 : (activeIndex.value + step + n) % n;
}

function onKeydown(event) {
  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault();
    move(event.key === "ArrowDown" ? 1 : -1);
  } else if (event.key === "Enter" && open.value && activeIndex.value >= 0) {
    event.preventDefault();
    pick(suggestions.value[activeIndex.value]);
  } else if (event.key === "Escape" && open.value) {
    event.preventDefault();
    event.stopPropagation();
    dismissed.value = true;
    activeIndex.value = -1;
  } else if (event.key === "Tab") {
    dismissed.value = true;
  }
}

onBeforeUnmount(() => clearTimeout(revealTimer));
</script>

<template>
  <div ref="root" class="comment-field">
    <input
      :id="inputId"
      ref="input"
      :value="modelValue"
      type="text"
      class="comment-input"
      placeholder="Comment"
      aria-label="Comment"
      autocomplete="off"
      enterkeyhint="done"
      role="combobox"
      aria-autocomplete="list"
      :aria-expanded="open ? 'true' : 'false'"
      :aria-controls="listId"
      :aria-activedescendant="activeId"
      :data-testid="testid"
      @input="onInput"
      @focus="onFocus"
      @blur="onBlur"
      @keydown="onKeydown"
    />
    <ul
      v-show="open"
      :id="listId"
      role="listbox"
      aria-label="Past comments"
      class="comment-suggestions"
      data-testid="comment-suggestions"
    >
      <li
        v-for="(entry, i) in suggestions"
        :id="`${listId}-${i}`"
        :key="entry.text"
        role="option"
        :aria-selected="i === activeIndex ? 'true' : 'false'"
        class="comment-option"
        :class="{ 'is-active': i === activeIndex }"
        data-testid="comment-option"
        @mousedown.prevent
        @click="pick(entry)"
      >
        <History :size="13" class="option-icon" aria-hidden="true" />
        <span class="option-text"
          >{{ parts(entry.text)[0] }}<mark>{{ parts(entry.text)[1] }}</mark>{{ parts(entry.text)[2] }}</span
        >
      </li>
    </ul>
  </div>
</template>

<style scoped>
.comment-field {
  scroll-margin-top: 0.75rem;
}

.comment-input {
  display: block;
  width: 100%;
  background: var(--field);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 0.55rem 0.75rem;
  font-size: 0.9rem;
  color: var(--text);
  margin-bottom: 0;
}

.comment-input:focus {
  outline: 2px solid var(--accent);
  outline-offset: 1px;
  border-color: transparent;
}

.comment-suggestions {
  list-style: none;
  margin: 0.4rem 0 0;
  padding: 0.25rem 0;
  background: var(--field-deep);
  border: 1px solid var(--border-strong);
  border-radius: 8px;
}

.comment-option {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  min-height: 44px;
  padding: 0 0.75rem;
  font-size: 0.9rem;
  color: var(--text);
  cursor: pointer;
  transition: background 0.12s;
}

.comment-option + .comment-option {
  border-top: 1px solid var(--border);
}

.comment-option:hover {
  background: rgba(255, 255, 255, 0.06);
}

.comment-option.is-active {
  background: var(--surface-2);
}

.option-icon {
  flex-shrink: 0;
  color: var(--muted-2);
}

.option-text {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.option-text mark {
  background: none;
  color: inherit;
  font-weight: 700;
}
</style>
