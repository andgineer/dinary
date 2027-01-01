import { beforeEach, describe, it, expect } from "vitest";
import { mount } from "@vue/test-utils";
import SwipeRow from "../src/components/SwipeRow.vue";

beforeEach(async () => {
  await allure.epic("Infrastructure");
  await allure.feature("Frontend");
  await allure.story("SwipeRow");
});

function pointer(slider, type, clientX) {
  const event = new Event(type, { bubbles: true, cancelable: true });
  Object.assign(event, { clientX, clientY: 50, pointerId: 1 });
  slider.element.dispatchEvent(event);
}

async function swipe(wrapper, distance) {
  const slider = wrapper.find(".row-slider");
  pointer(slider, "pointerdown", 300);
  pointer(slider, "pointermove", 290);
  pointer(slider, "pointermove", 300 - distance);
  pointer(slider, "pointerup", 300 - distance);
  await wrapper.vm.$nextTick();
}

function mountRow(props = {}) {
  return mount(SwipeRow, {
    props,
    slots: {
      panel: `<template #panel="{ isCommit }"><button class="act" :data-commit="isCommit">Act</button></template>`,
      default: `<template #default="{ close }"><span class="text">Row</span><button class="chip" @click.stop="close">Chip</button></template>`,
    },
  });
}

const offset = (w) => w.find(".row-slider").element.style.transform;
const panel = (w) => w.find(".row-panel").element.style;

describe("SwipeRow — gestures", () => {
  it("emits tap when the row is clicked without a drag", async () => {
    const w = mountRow();
    await w.find(".text").trigger("click");
    expect(w.emitted("tap")).toHaveLength(1);
  });

  it("opens the panel on a short swipe, without tap or commit", async () => {
    const w = mountRow();
    await swipe(w, 50);
    await w.find(".row-slider").trigger("click");
    expect(offset(w)).toBe("translateX(-84px)");
    expect(panel(w).pointerEvents).toBe("auto");
    expect(w.emitted("tap")).toBeUndefined();
    expect(w.emitted("commit")).toBeUndefined();
  });

  it("emits commit on a long swipe and closes", async () => {
    const w = mountRow();
    await swipe(w, 70);
    expect(w.emitted("commit")).toHaveLength(1);
    expect(offset(w)).toBe("");
    expect(panel(w).pointerEvents).toBe("none");
  });

  it("uses the given panel width and commit distance", async () => {
    const w = mountRow({ panelWidth: 168, commitOver: 100 });
    expect(panel(w).width).toBe("168px");
    await swipe(w, 90);
    expect(w.emitted("commit")).toBeUndefined();
    expect(offset(w)).toBe("translateX(-168px)");
  });

  it("tells the panel when releasing would commit", async () => {
    const w = mountRow();
    const slider = w.find(".row-slider");
    pointer(slider, "pointerdown", 300);
    pointer(slider, "pointermove", 290);
    pointer(slider, "pointermove", 230);
    await w.vm.$nextTick();
    expect(w.find(".act").attributes("data-commit")).toBe("true");
  });
});

describe("SwipeRow — closing", () => {
  it("closes after a panel button is clicked", async () => {
    const w = mountRow();
    await swipe(w, 50);
    await w.find(".act").trigger("click");
    expect(offset(w)).toBe("");
    expect(w.emitted("tap")).toBeUndefined();
  });

  it("lets the content close the row", async () => {
    const w = mountRow();
    await swipe(w, 50);
    await w.find(".chip").trigger("click");
    expect(offset(w)).toBe("");
  });

  it("closes when another row opens and can be opened again", async () => {
    const first = mountRow();
    const second = mountRow();
    await swipe(first, 50);
    await swipe(second, 50);
    expect(offset(first)).toBe("");
    expect(offset(second)).toBe("translateX(-84px)");
    await swipe(first, 50);
    expect(offset(first)).toBe("translateX(-84px)");
    expect(offset(second)).toBe("");
  });
});

describe("SwipeRow — warning", () => {
  it("marks the row only when asked", async () => {
    const w = mountRow();
    expect(w.classes()).not.toContain("row-wrap--warning");
    await w.setProps({ warning: true });
    expect(w.classes()).toContain("row-wrap--warning");
  });
});
