<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { LoaderCircle, XCircle } from 'lucide-vue-next';

const props = defineProps<{
  file: File | null;
  pageStart: number;
  pageEnd: number;
}>();

const host = ref<HTMLDivElement | null>(null);
const state = ref<'idle' | 'loading' | 'ready' | 'error'>('idle');
const error = ref('');
const zoom = ref(1);
const zoomOpen = ref(false);
const refining = ref(false);
const ZOOM_LEVELS = [0.6, 0.75, 0.9, 1, 1.15, 1.3, 1.5, 1.75, 2];
const percent = computed(() => Math.round(zoom.value * 100));

let token = 0;
let documentTask: { destroy: () => Promise<void> } | null = null;
let refineTimer: number | null = null;

function applyZoom() {
  if (!host.value) return;
  for (const wrap of host.value.querySelectorAll<HTMLElement>('.mp-segment-page-wrap')) {
    wrap.style.width = `${zoom.value * 100}%`;
    wrap.style.maxWidth = `${820 * zoom.value}px`;
  }
}

function scheduleRefine() {
  if (refineTimer !== null) window.clearTimeout(refineTimer);
  refineTimer = window.setTimeout(() => {
    refineTimer = null;
    void renderPages(false);
  }, 320);
}

function setZoom(value: number) {
  zoom.value = value;
  applyZoom();
  scheduleRefine();
}

function changeZoom(direction: -1 | 1) {
  const current = ZOOM_LEVELS.findIndex((value) => value >= zoom.value - 0.001);
  const index = Math.min(
    ZOOM_LEVELS.length - 1,
    Math.max(0, (current < 0 ? ZOOM_LEVELS.length - 1 : current) + direction),
  );
  setZoom(ZOOM_LEVELS[index] ?? 1);
}

function resetZoom() {
  setZoom(1);
}

async function renderPages(clear = true) {
  const current = ++token;
  const renderZoom = zoom.value;
  refining.value = !clear;

  if (documentTask) {
    try {
      await documentTask.destroy();
    } catch {
      // 上一次渲染已失效，忽略。
    }
    documentTask = null;
  }
  if (clear && host.value) host.value.innerHTML = '';
  if (!props.file) {
    state.value = 'idle';
    refining.value = false;
    return;
  }

  state.value = 'loading';
  error.value = '';
  try {
    const pdfjs = await import('pdfjs-dist');
    pdfjs.GlobalWorkerOptions.workerSrc = '/pdf.worker.min.mjs';
    const data = new Uint8Array(await props.file.arrayBuffer());
    const loadingTask = pdfjs.getDocument({ data });
    const pdf = await loadingTask.promise;
    if (current !== token) {
      await loadingTask.destroy();
      return;
    }
    documentTask = loadingTask;

    const start = Math.max(1, Math.floor(props.pageStart));
    const end = Math.min(pdf.numPages, Math.floor(props.pageEnd));

    // 按实际显示宽度、缩放比例和屏幕像素密度渲染，避免 canvas 被拉伸后发虚。
    const hostWidth = host.value?.clientWidth ?? 860;
    const targetWidth = Math.min(820, Math.max(280, hostWidth - 24));
    const dpr = Math.min(2, Math.max(1, window.devicePixelRatio || 1));
    const pageCount = Math.max(1, end - start + 1);
    const maxScale = pageCount > 8 ? 2.5 : 4.0;
    const fragment = document.createDocumentFragment();

    for (let number = start; number <= end; number += 1) {
      if (current !== token) return;
      const page = await pdf.getPage(number);
      const baseViewport = page.getViewport({ scale: 1 });
      const scale = Math.min(
        maxScale,
        Math.max(1.2, (targetWidth * renderZoom * dpr) / baseViewport.width),
      );
      const viewport = page.getViewport({ scale });
      const canvas = document.createElement('canvas');
      canvas.className = 'mp-segment-page-canvas';
      canvas.width = Math.floor(viewport.width);
      canvas.height = Math.floor(viewport.height);
      const context = canvas.getContext('2d');
      if (!context) throw new Error('浏览器无法创建页面画布');
      await page.render({ canvas, canvasContext: context, viewport }).promise;
      if (current !== token) return;

      const wrap = document.createElement('div');
      wrap.className = 'mp-segment-page-wrap';
      wrap.style.width = `${renderZoom * 100}%`;
      wrap.style.maxWidth = `${820 * renderZoom}px`;
      const label = document.createElement('div');
      label.className = 'mp-segment-page-label';
      label.textContent = `第 ${number} 页`;
      wrap.append(label, canvas);
      fragment.append(wrap);
      page.cleanup();
    }
    if (current !== token) return;
    host.value?.replaceChildren(fragment);
    applyZoom();
    state.value = 'ready';
    refining.value = false;
  } catch (err) {
    if (current === token) {
      state.value = 'error';
      error.value = err instanceof Error ? err.message : String(err);
      refining.value = false;
    }
  }
}

watch(
  () => [props.file, props.pageStart, props.pageEnd] as const,
  () => void renderPages(true),
  { immediate: true },
);

onBeforeUnmount(() => {
  token += 1;
  if (refineTimer !== null) window.clearTimeout(refineTimer);
  if (documentTask) void documentTask.destroy().catch(() => undefined);
  documentTask = null;
});
</script>

<template>
  <div class="mp-segment-pages">
    <div class="mp-segment-zoom">
      <button
        class="mp-segment-zoom-toggle"
        type="button"
        :aria-expanded="zoomOpen"
        aria-label="缩放"
        @click="zoomOpen = !zoomOpen"
      >
        {{ percent }}%
      </button>
      <div v-if="zoomOpen" class="mp-segment-zoom-panel">
        <button type="button" aria-label="缩小" :disabled="zoom <= ZOOM_LEVELS[0]" @click="changeZoom(-1)">
          −
        </button>
        <span>{{ percent }}%</span>
        <button type="button" aria-label="放大" :disabled="zoom >= ZOOM_LEVELS[ZOOM_LEVELS.length - 1]" @click="changeZoom(1)">
          +
        </button>
        <button type="button" class="fit" @click="resetZoom">适应宽度</button>
      </div>
    </div>
    <div v-if="state === 'loading'" class="mp-inline-state">
      <LoaderCircle :size="15" class="mp-spin" />{{ refining ? '正在提高清晰度…' : '正在渲染原版面…' }}
    </div>
    <div v-if="state === 'error'" class="mp-hint bad">
      <XCircle :size="14" />无法渲染原版面：{{ error }}
    </div>
    <div ref="host" class="mp-segment-pages-host" />
  </div>
</template>
