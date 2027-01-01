<script>
import { shallowRef } from "vue";

const openRow = shallowRef(null);
</script>

<script setup>
import { watch } from "vue";
import { useSwipeRow } from "../composables/useSwipeRow.js";

const props = defineProps({
  panelWidth: { type: Number, default: 84 },
  commitOver: { type: Number, default: 60 },
  warning: { type: Boolean, default: false },
});
const emit = defineEmits(["tap", "commit"]);

const {
  sliderEl,
  isOpen,
  isCommit,
  onPointerDown,
  onPointerMove,
  endDrag,
  wasDragged,
  shouldFireTap,
  close,
} = useSwipeRow({
  panelWidth: props.panelWidth,
  commitOver: props.commitOver,
  onPrimary: () => emit("commit"),
});

const rowKey = Symbol();

watch(isOpen, (open) => {
  if (open) openRow.value = rowKey;
});

watch(openRow, (key) => {
  if (isOpen.value && key !== rowKey) close();
});

// The browser clicks whatever a drag ends on; a keyboard click has no pointer and detail 0.
function swallowDragClick(event) {
  if (event.detail > 0 && wasDragged()) event.stopPropagation();
}

function onRowClick() {
  if (shouldFireTap()) emit("tap");
}
</script>

<template>
  <div class="row-wrap" :class="{ 'row-wrap--warning': warning }">
    <div
      class="row-panel"
      :style="{ width: `${panelWidth}px`, pointerEvents: isOpen ? 'auto' : 'none' }"
      @click="close"
    >
      <slot name="panel" :is-commit="isCommit" />
    </div>

    <div
      ref="sliderEl"
      class="row-slider"
      @pointerdown="onPointerDown"
      @pointermove="onPointerMove"
      @pointerup="endDrag"
      @pointercancel="endDrag"
      @click.capture="swallowDragClick"
      @click="onRowClick"
    >
      <slot :close="close" />
    </div>
  </div>
</template>

<style scoped>
.row-wrap {
  position: relative;
  overflow: hidden;
  background-color: var(--bg);
  border-radius: 10px;
  border: 1px solid var(--border);
  margin-bottom: 0.5rem;
}

.row-wrap--warning {
  border-left: 4px solid var(--warning);
  border-radius: 0 10px 10px 0;
}

.row-panel {
  position: absolute;
  top: 0;
  bottom: 0;
  right: 0;
  display: flex;
  align-items: stretch;
}

:slotted(.panel-btn) {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  flex: 1;
  background: var(--surface-2);
  border: none;
  color: var(--text);
  font-size: 0.72rem;
  cursor: pointer;
  transition: background 0.15s, flex 0.15s;
}

.row-slider {
  position: relative;
  z-index: 1;
  background-color: var(--bg);
  touch-action: pan-y;
  user-select: none;
  padding: 0.5rem 0.75rem;
  transition: transform 0.2s cubic-bezier(0.4, 0, 0.2, 1);
  cursor: pointer;
}

.row-wrap--warning .row-slider {
  background-image: linear-gradient(rgba(245, 158, 11, 0.07), rgba(245, 158, 11, 0.07));
}
</style>
