<script setup>
import { onMounted, ref } from "vue";
import { useCategoryTemplateStore } from "../stores/categoryTemplate.js";
import { useToastStore } from "../stores/toast.js";
import TemplatePreviewPicker from "../components/TemplatePreviewPicker.vue";

const store = useCategoryTemplateStore();
const toast = useToastStore();

const applying = ref(false);

async function init() {
  try {
    await store.ensureTemplates();
  } catch (e) {
    toast.show(e?.message || "Failed to load category sets", "error");
  }
}

async function apply(code) {
  if (applying.value) return;
  applying.value = true;
  try {
    await store.applyTemplate(code);
  } catch (e) {
    toast.show(e?.message || "Failed to apply category set", "error");
  } finally {
    applying.value = false;
  }
}

onMounted(init);
</script>

<template>
  <main class="onboarding" data-testid="onboarding-template">
    <h1>Welcome to Dinary</h1>
    <p class="subtitle">Pick the category set that fits you — you can switch later.</p>

    <div class="lang-row" role="group" aria-label="Language" data-testid="lang-select">
      <button
        v-for="l in store.availableLangs"
        :key="l"
        type="button"
        class="lang-btn"
        :class="{ 'is-active': l === store.lang }"
        @click="store.lang = l"
      >
        {{ l.toUpperCase() }}
      </button>
    </div>

    <TemplatePreviewPicker
      :templates="store.templates"
      :lang="store.lang"
      :active-code="null"
      :applying="applying"
      @apply="apply"
    />
  </main>
</template>

<style scoped>
.onboarding {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  max-width: 480px;
  width: 100%;
  margin: 0 auto;
  padding: 2rem 1.25rem;
}

.onboarding h1 {
  font-size: 1.4rem;
  font-weight: 600;
  margin-bottom: 0.4rem;
}

.subtitle {
  font-size: 0.88rem;
  color: var(--muted);
  margin-bottom: 1.25rem;
}

.lang-row {
  display: flex;
  gap: 0.4rem;
  margin-bottom: 1.25rem;
}

.lang-btn {
  padding: 0.35rem 0.8rem;
  background: var(--field);
  border: 1px solid var(--border);
  border-radius: 999px;
  color: var(--muted);
  font-size: 0.8rem;
  font-weight: 600;
  cursor: pointer;
  width: auto;
}

.lang-btn.is-active {
  color: var(--text);
  border-color: var(--accent);
}
</style>
