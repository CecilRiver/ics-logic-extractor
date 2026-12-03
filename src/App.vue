<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { FileText, Network, ShieldCheck } from 'lucide-vue-next';

const DEFAULT_SCALE = 1.2;
const MIN_SCALE = 1;
const MAX_SCALE = 1.6;
const STEP = 0.1;
const STORAGE_KEY = 'manual-traffic-tools:font-scale';

function clampScale(value: number): number {
  return Math.min(MAX_SCALE, Math.max(MIN_SCALE, Math.round(value * 10) / 10));
}

function readStoredScale(): number {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return DEFAULT_SCALE;
    const value = Number(raw);
    return Number.isFinite(value) ? clampScale(value) : DEFAULT_SCALE;
  } catch {
    return DEFAULT_SCALE;
  }
}

function applyScale(value: number): void {
  document.documentElement.style.setProperty('--mp-font-scale', String(value));
}

function saveScale(value: number): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, String(value));
  } catch {
    // localStorage 不可用时仅当前会话生效。
  }
}

const fontScale = ref(readStoredScale());
const fontPanelOpen = ref(false);
const fontPercent = computed(() => Math.round(fontScale.value * 100));

applyScale(fontScale.value);
watch(fontScale, (value) => {
  applyScale(value);
  saveScale(value);
});

function setScale(value: number): void {
  fontScale.value = clampScale(value);
}

function decreaseScale(): void {
  setScale(fontScale.value - STEP);
}

function increaseScale(): void {
  setScale(fontScale.value + STEP);
}

function resetScale(): void {
  setScale(DEFAULT_SCALE);
}
</script>

<template>
  <div class="mp-app">
    <header class="mp-topbar">
      <RouterLink class="mp-brand" to="/manual">
        <span class="mp-mark"><ShieldCheck :size="19" /></span>
        <span>
          <strong>业务逻辑提取工具</strong>
          <small>OPERATION SPEC &amp; TRAFFIC</small>
        </span>
      </RouterLink>

      <nav class="mp-nav" aria-label="工具导航">
        <RouterLink to="/manual"><FileText :size="15" />操作规范解析</RouterLink>
        <RouterLink to="/traffic"><Network :size="15" />控制程序解析</RouterLink>
      </nav>

      <div class="mp-font-control" :class="{ 'is-open': fontPanelOpen }">
        <div v-if="fontPanelOpen" class="mp-font-stepper">
          <button
            type="button"
            :disabled="fontScale <= MIN_SCALE"
            title="缩小字体"
            aria-label="缩小字体"
            @click="decreaseScale"
          >A−</button>
          <button
            type="button"
            class="mp-font-value"
            title="点击恢复默认字号"
            aria-label="恢复默认字号"
            @click="resetScale"
          >{{ fontPercent }}%</button>
          <button
            type="button"
            :disabled="fontScale >= MAX_SCALE"
            title="放大字体"
            aria-label="放大字体"
            @click="increaseScale"
          >A+</button>
        </div>
        <button
          type="button"
          class="mp-font-toggle"
          :class="{ active: fontPanelOpen }"
          title="字体大小"
          aria-label="字体大小"
          :aria-expanded="fontPanelOpen"
          @click="fontPanelOpen = !fontPanelOpen"
        >Aa</button>
      </div>
    </header>

    <main class="mp-main mp-with-quick-nav">
      <!-- 缓存路由页面：切到控制程序解析再回来时，操作规范的分段与抽取结果不会丢失。 -->
      <RouterView v-slot="{ Component }">
        <KeepAlive>
          <component :is="Component" />
        </KeepAlive>
      </RouterView>
    </main>
  </div>
</template>
