<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, shallowRef, watch } from 'vue';
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileJson,
  FileText,
  History,
  LoaderCircle,
  Play,
  RotateCcw,
  ServerOff,
  Sparkles,
  Square,
  Upload,
  X,
  XCircle,
} from 'lucide-vue-next';
import {
  buildMarkdown,
  buildOperationRows,
  downloadJson,
  downloadText,
  ensureBaselineOperations,
  mergeExtractions,
  type ManualDevice,
  type ManualExtraction,
  type ManualLogicRow,
  type ManualRunSummary,
  type ManualSegment,
  type ManualSegmentExtraction,
  type ManualStage,
  type ManualTopologyRow,
  type Sourced,
} from '@/domain/manual';
import { fetchHealth } from '@/services/manual/client';
import { buildSegments } from '@/services/manual/chunk';
import {
  deleteManualRun,
  listManualRuns,
  loadManualRun,
  saveManualRun,
  type ManualRunPayload,
} from '@/services/manual/history';
import { createRun, runExtraction, type SegmentRun } from '@/services/manual/orchestrator';
import { extractPdfPages, splitPlainText } from '@/services/manual/pdf';
import { renderSegmentPreview } from '@/services/manual/preview';
import DevicesTable from './DevicesTable.vue';
import OperationTable from './OperationTable.vue';
import SegmentPages from './SegmentPages.vue';
import TopologyTable from './TopologyTable.vue';
import '@/styles/history.css';
import '@/styles/quick-nav.css';
import './manual-extraction.css';

type Tab = 'devices' | 'topology' | 'operations' | 'raw';

const TABS: { id: Tab; label: string }[] = [
  { id: 'devices', label: '设备' },
  { id: 'topology', label: '业务拓扑' },
  { id: 'operations', label: '业务逻辑' },
  { id: 'raw', label: '原始输出' },
];

const STAGES: ManualStage[] = ['devices', 'topology', 'logic'];

const STAGE_LABEL: Record<ManualStage, string> = {
  devices: '设备抽取',
  topology: '业务拓扑',
  logic: '业务逻辑',
};

interface FileMeta {
  name: string;
  size: number;
  kind: 'pdf' | 'text';
  pageCount: number;
}

const formatNumber = (value: number) => value.toLocaleString('zh-CN');
const isAbort = (error: unknown) => error instanceof DOMException && error.name === 'AbortError';
const errorMessage = (error: unknown) => (error instanceof Error ? error.message : String(error));

const file = shallowRef<File | null>(null);
const fileMeta = ref<FileMeta | null>(null);
const uploadCard = ref<HTMLElement | null>(null);
const extractCard = ref<HTMLElement | null>(null);
const resultsSection = ref<HTMLElement | null>(null);
const uploadCollapsed = ref(false);
const extractCollapsed = ref(false);
const resultsCollapsed = ref(false);
const previewSegment = ref<ManualSegment | null>(null);
const previewView = ref<'page' | 'formatted' | 'raw'>('formatted');
const previewHtml = computed(() =>
  previewSegment.value ? renderSegmentPreview(previewSegment.value.text) : '',
);
const pages = ref<string[]>([]);
const readState = ref<'idle' | 'reading' | 'ready' | 'error'>('idle');
const readError = ref('');
const warnings = ref<string[]>([]);
const options = ref({ pagesPerSegment: 4, maxChars: 12000, headerPct: 8, footerPct: 9 });
const runs = ref<Record<number, SegmentRun>>({});
const running = ref(false);
/** 一轮抽取正常结束（含个别分段失败），与主动停止、致命错误区分开。 */
const runFinished = ref(false);
const fatalError = ref('');
const notice = ref('');
const dragging = ref(false);
const activeSegment = ref<'all' | number>('all');
const tab = ref<Tab>('operations');
const health = ref<{ configured: boolean; model: string } | null>(null);
const healthError = ref('');
const fileInput = ref<HTMLInputElement | null>(null);
const historyRuns = ref<ManualRunSummary[]>([]);
const historyName = ref('');
const historyOpen = ref(false);
const historyLoading = ref(false);
const historyOpening = ref(false);
const historyError = ref('');
const deleteTarget = ref('');
const deleting = ref(false);

let abortController: AbortController | null = null;
let healthController: AbortController | null = null;

const segments = computed(() =>
  buildSegments(pages.value, {
    pagesPerSegment: options.value.pagesPerSegment,
    maxChars: options.value.maxChars,
  }),
);

onMounted(() => {
  const controller = new AbortController();
  healthController = controller;
  fetchHealth(controller.signal)
    .then((value) => {
      health.value = value;
      healthError.value = '';
    })
    .catch((error: unknown) => {
      if (isAbort(error)) return;
      health.value = null;
      healthError.value = errorMessage(error);
    });
  void refreshHistory();
  document.addEventListener('keydown', onGlobalKeydown);
});

onUnmounted(() => {
  healthController?.abort();
  abortController?.abort();
  document.removeEventListener('keydown', onGlobalKeydown);
});

function formatHistoryTime(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', { hour12: false });
}

async function scrollToSection(target: HTMLElement | null) {
  await nextTick();
  target?.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function goUpload() {
  uploadCollapsed.value = false;
  void scrollToSection(uploadCard.value);
}

function goExtract() {
  extractCollapsed.value = false;
  void scrollToSection(extractCard.value);
}

function goResults() {
  resultsCollapsed.value = false;
  void scrollToSection(resultsSection.value);
}

function openSegment(segment: ManualSegment) {
  previewSegment.value = segment;
  previewView.value = file.value && fileMeta.value?.kind === 'pdf' ? 'page' : 'formatted';
}

function closeSegment() {
  previewSegment.value = null;
}

function onGlobalKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') previewSegment.value = null;
}

async function refreshHistory() {
  historyLoading.value = true;
  try {
    historyRuns.value = await listManualRuns();
    historyError.value = '';
  } catch (error) {
    historyError.value = errorMessage(error);
  } finally {
    historyLoading.value = false;
  }
}

async function removeHistory(name: string) {
  if (deleting.value || running.value || historyOpening.value) return;
  const wasCurrent = historyName.value === name;
  deleting.value = true;
  historyError.value = '';
  try {
    await deleteManualRun(name);
    deleteTarget.value = '';
    if (wasCurrent) {
      historyName.value = '';
      notice.value = '已删除历史记录，当前结果仍保留，可重新保存';
    }
    await refreshHistory();
  } catch (error) {
    historyError.value = errorMessage(error);
  } finally {
    deleting.value = false;
  }
}

watch(historyOpen, (open) => {
  if (!open) deleteTarget.value = '';
});

function historyPayload(): ManualRunPayload | null {
  if (!fileMeta.value || !pages.value.length) return null;
  const active = Object.values(runs.value).filter(
    (run) => run.status === 'done' || run.status === 'error',
  );
  if (!active.some((run) => run.status === 'done')) return null;
  return {
    source: fileMeta.value.name,
    model: modelName.value,
    fileMeta: { ...fileMeta.value },
    options: { ...options.value },
    segments: segments.value.map((segment) => {
      const run = runs.value[segment.index];
      return {
        index: segment.index,
        pageStart: segment.pageStart,
        pageEnd: segment.pageEnd,
        chars: segment.chars,
        status: run?.status ?? 'pending',
      };
    }),
    pages: pages.value,
    runs: active,
  };
}

async function saveHistory(updateExisting: boolean) {
  const payload = historyPayload();
  if (!payload) return;
  try {
    const name = updateExisting && historyName.value
      ? await saveManualRun(payload, historyName.value)
      : await saveManualRun(payload);
    historyName.value = name;
    historyError.value = '';
    await refreshHistory();
  } catch (error) {
    historyError.value = `历史保存失败：${errorMessage(error)}`;
  }
}

async function openHistory(name: string) {
  if (running.value) return;
  historyOpening.value = true;
  historyError.value = '';
  try {
    const detail = await loadManualRun(name);
    const loaded: Record<number, SegmentRun> = {};
    for (const run of detail.runs) loaded[run.index] = run;
    file.value = null;
    fileMeta.value = detail.meta.fileMeta;
    pages.value = detail.pages;
    options.value = { ...detail.meta.options };
    runs.value = loaded;
    readState.value = 'ready';
    readError.value = '';
    warnings.value = [];
    fatalError.value = '';
    notice.value = `已载入历史运行：${detail.meta.source}`;
    activeSegment.value = 'all';
    tab.value = 'operations';
    runFinished.value = true;
    historyName.value = name;
    historyOpen.value = false;
    resultsCollapsed.value = false;
    void scrollToSection(resultsSection.value);
  } catch (error) {
    historyError.value = errorMessage(error);
  } finally {
    historyOpening.value = false;
  }
}

// 分段口径变化后旧结果不再对应，直接清空，避免页码错位。
function updateChunkOptions(patch: Partial<typeof options.value>) {
  Object.assign(options.value, patch);
  runs.value = {};
  activeSegment.value = 'all';
  fatalError.value = '';
  notice.value = '';
  runFinished.value = false;
  historyName.value = '';
}

async function loadPdf(source: File) {
  readState.value = 'reading';
  readError.value = '';
  warnings.value = [];
  runs.value = {};
  activeSegment.value = 'all';
  fatalError.value = '';
  notice.value = '';
  historyName.value = '';
  try {
    const result = await extractPdfPages(source, {
      headerRatio: options.value.headerPct / 100,
      footerRatio: options.value.footerPct / 100,
    });
    pages.value = result.pages;
    warnings.value = result.warnings;
    fileMeta.value = {
      name: source.name,
      size: source.size,
      kind: 'pdf',
      pageCount: result.pages.length,
    };
    readState.value = 'ready';
    notice.value = '文档已就绪，点击「提取业务逻辑」生成业务逻辑。';
    extractCollapsed.value = false;
  } catch (error) {
    pages.value = [];
    readState.value = 'error';
    readError.value = `PDF 解析失败：${errorMessage(error)}`;
  }
}

async function loadFile(next: File) {
  if (running.value) return;
  const ext = next.name.split('.').pop()?.toLowerCase() ?? '';
  if (!['pdf', 'txt', 'md', 'markdown'].includes(ext)) {
    readState.value = 'error';
    readError.value = '仅支持 PDF、TXT 与 Markdown 文件。';
    return;
  }
  if (next.size > 30 * 1024 * 1024) {
    readState.value = 'error';
    readError.value = '文件超过 30 MB，请先拆分后再上传。';
    return;
  }

  file.value = next;
  fileMeta.value = null;
  pages.value = [];
  runs.value = {};
  activeSegment.value = 'all';
  fatalError.value = '';
  notice.value = '';
  runFinished.value = false;
  historyName.value = '';
  historyError.value = '';

  if (ext === 'pdf') {
    await loadPdf(next);
    return;
  }

  readState.value = 'reading';
  try {
    const text = await next.text();
    const parts = splitPlainText(text, 1);
    pages.value = parts;
    fileMeta.value = { name: next.name, size: next.size, kind: 'text', pageCount: 1 };
    readState.value = 'ready';
    notice.value = '文档已就绪，点击「提取业务逻辑」生成业务逻辑。';
    extractCollapsed.value = false;
    if (!parts.length) warnings.value = ['文件中没有可抽取的文本。'];
  } catch (error) {
    readState.value = 'error';
    readError.value = `文件读取失败：${errorMessage(error)}`;
  }
}

function onFileChange(event: Event) {
  const input = event.target as HTMLInputElement;
  const next = input.files?.[0];
  if (next) void loadFile(next);
  input.value = '';
}

function openFilePicker() {
  fileInput.value?.click();
}

function onDrop(event: DragEvent) {
  dragging.value = false;
  const next = event.dataTransfer?.files?.[0];
  if (next) void loadFile(next);
}

function reset() {
  if (running.value) return;
  file.value = null;
  fileMeta.value = null;
  pages.value = [];
  runs.value = {};
  readState.value = 'idle';
  readError.value = '';
  warnings.value = [];
  fatalError.value = '';
  notice.value = '';
  activeSegment.value = 'all';
  tab.value = 'operations';
  runFinished.value = false;
  historyName.value = '';
  historyError.value = '';
  uploadCollapsed.value = false;
  extractCollapsed.value = false;
  resultsCollapsed.value = false;
  if (fileInput.value) fileInput.value.value = '';
}

const clamp = (value: number, min: number, max: number, fallback: number) => {
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return fallback;
  return Math.min(max, Math.max(min, Math.round(parsed)));
};

function onPagesChange(event: Event) {
  const value = clamp(Number((event.target as HTMLInputElement).value), 1, 20, 1);
  updateChunkOptions({ pagesPerSegment: value });
}

function onMaxCharsChange(event: Event) {
  const value = clamp(Number((event.target as HTMLInputElement).value), 1000, 30000, 12000);
  updateChunkOptions({ maxChars: value });
}

function onHeaderChange(event: Event) {
  options.value.headerPct = clamp(Number((event.target as HTMLInputElement).value), 0, 25, 0);
}

function onFooterChange(event: Event) {
  options.value.footerPct = clamp(Number((event.target as HTMLInputElement).value), 0, 25, 0);
}

type RunMode = 'full' | 'attributes';

async function start(targets: ManualSegment[] = segments.value, mode: RunMode = 'full') {
  if (running.value || !targets.length) return;
  if (!health.value?.configured) {
    fatalError.value = '未配置 DEEPSEEK_API_KEY，暂时无法抽取。';
    return;
  }

  const controller = new AbortController();
  abortController = controller;
  runFinished.value = false;
  running.value = true;
  fatalError.value = '';
  notice.value = '';
  extractCollapsed.value = false;

  if (mode === 'full') {
    const seeded = { ...runs.value };
    for (const segment of targets) seeded[segment.index] = createRun(segment);
    runs.value = seeded;
    historyName.value = '';
  }

  try {
    const result = await runExtraction({
      segments: targets,
      signal: controller.signal,
      // 属性提取模式复用已抽取的设备结果，从业务拓扑阶段继续。
      existing: mode === 'attributes' ? runs.value : undefined,
      onUpdate: (run) => {
        runs.value = { ...runs.value, [run.index]: run };
      },
    });
    const failedCount = result.runs.filter((run) => run.status === 'error').length;
    runFinished.value = true;
    if (mode === 'attributes' && result.runs.some((run) => run.status === 'done')) {
      tab.value = 'operations';
      notice.value = failedCount
        ? `提取业务逻辑结束：${failedCount} 个分段失败，可单独重试；已成功的结果可继续复核。`
        : '提取业务逻辑完成：操作对象与操作值域见「业务逻辑」表。';
      resultsCollapsed.value = false;
      void scrollToSection(resultsSection.value);
      void saveHistory(true);
      return;
    }
    notice.value = failedCount
      ? `抽取结束：${failedCount} 个分段失败，可单独重试；已成功的结果可继续复核。`
      : '抽取完成，可切换分段复核并导出结果。';
    resultsCollapsed.value = false;
    void scrollToSection(resultsSection.value);
    void saveHistory(false);
  } catch (error) {
    if (isAbort(error)) {
      notice.value = '已停止抽取。未完成的分段可以单独重试。';
      const next: Record<number, SegmentRun> = {};
      for (const [key, run] of Object.entries(runs.value)) {
        next[Number(key)] =
          run.status === 'running' ? { ...run, status: 'error', stage: null, error: '已停止' } : run;
      }
      runs.value = next;
    } else {
      fatalError.value = errorMessage(error);
    }
  } finally {
    running.value = false;
    abortController = null;
  }
}

function stop() {
  abortController?.abort();
}

function clearResults() {
  runs.value = {};
  activeSegment.value = 'all';
  notice.value = '';
  historyName.value = '';
}

function reparsePdf() {
  if (file.value) void loadPdf(file.value);
}

const completed = computed(() =>
  segments.value.filter((segment) => runs.value[segment.index]?.status === 'done').length,
);

const failed = computed(() =>
  segments.value.filter((segment) => runs.value[segment.index]?.status === 'error'),
);

const progress = computed(() => {
  if (!segments.value.length) return 0;
  let score = 0;
  for (const segment of segments.value) {
    const run = runs.value[segment.index];
    if (!run) continue;
    if (run.status === 'done') score += 1;
    else if (run.status === 'running') {
      score += run.stage === 'devices' ? 0.12 : run.stage === 'topology' ? 0.45 : 0.78;
    }
  }
  return score / segments.value.length;
});

const extractions = computed<ManualSegmentExtraction[]>(() => {
  const list: ManualSegmentExtraction[] = [];
  for (const segment of segments.value) {
    const run = runs.value[segment.index];
    if (!run) continue;
    if (run.status !== 'done' && !run.devices.length && !run.topology.length && !run.logic.length) {
      continue;
    }
    list.push({
      index: segment.index,
      pageStart: segment.pageStart,
      pageEnd: segment.pageEnd,
      devices: run.devices,
      topology: run.topology,
      logic: run.logic,
      issues: run.issues,
      raw: run.raw,
    });
  }
  return list;
});

const merged = computed(() => mergeExtractions(extractions.value));
const hasData = computed(() =>
  extractions.value.some((item) => item.devices.length || item.topology.length || item.logic.length),
);
const currentRun = computed(() =>
  activeSegment.value === 'all' ? null : runs.value[activeSegment.value] ?? null,
);

const deviceRows = computed<Sourced<ManualDevice>[]>(() =>
  activeSegment.value === 'all'
    ? merged.value.devices
    : (currentRun.value?.devices ?? []).map((row) => ({ row, sources: [activeSegment.value as number] })),
);

const topologyRows = computed<Sourced<ManualTopologyRow>[]>(() =>
  activeSegment.value === 'all'
    ? merged.value.topology
    : (currentRun.value?.topology ?? []).map((row) => ({
        row,
        sources: [activeSegment.value as number],
      })),
);

const logicRows = computed<Sourced<ManualLogicRow>[]>(() =>
  activeSegment.value === 'all'
    ? merged.value.logic
    : (currentRun.value?.logic ?? []).map((row) => ({
        row,
        sources: [activeSegment.value as number],
      })),
);

const operationRows = computed(() => {
  const rows = buildOperationRows(topologyRows.value, logicRows.value);
  if (!rows.length && !runFinished.value) return rows;
  return ensureBaselineOperations(rows);
});

const modelName = computed(() => {
  for (const segment of segments.value) {
    const run = runs.value[segment.index];
    if (run?.model) return run.model;
  }
  return health.value?.model ?? '';
});

const baseName = computed(() => (fileMeta.value?.name ?? 'manual').replace(/\.[^.]+$/, ''));

function extractionPayload(): ManualExtraction {
  return {
    schemaVersion: 1,
    source: fileMeta.value?.name ?? 'manual',
    exportedAt: new Date().toISOString(),
    model: modelName.value,
    segments: extractions.value,
  };
}

function exportJson() {
  const payload = extractionPayload();
  downloadJson(`${baseName.value}-抽取结果.json`, {
    schemaVersion: 1,
    source: payload.source,
    exportedAt: payload.exportedAt,
    model: payload.model,
    operations: operationRows.value.map((row) => ({
      targetDevice: row.targetDevice,
      operationVariable: row.operationVariable,
      operationRange: row.operationRange,
      precondition: row.precondition,
      isTrip: row.isTrip,
      sources: row.sources,
    })),
  });
}

function exportMarkdown() {
  downloadText(
    `${baseName.value}-抽取结果.md`,
    buildMarkdown(extractionPayload(), merged.value),
  );
}

const scope = computed(() =>
  activeSegment.value === 'all'
    ? {
        devices: merged.value.devices.length,
        topology: merged.value.topology.length,
        operations: operationRows.value.length,
        sources: extractions.value.length,
      }
    : {
        devices: currentRun.value?.devices.length ?? 0,
        topology: currentRun.value?.topology.length ?? 0,
        operations: operationRows.value.length,
        sources: 1,
      },
);

const activeIssues = computed(() => {
  if (activeSegment.value === 'all') {
    return extractions.value.filter((item) => item.issues.length);
  }
  const run = currentRun.value;
  return run?.issues.length
    ? [{ index: activeSegment.value as number, issues: run.issues }]
    : [];
});

const canStart = computed(
  () =>
    Boolean(health.value?.configured) &&
    !running.value &&
    segments.value.length > 0 &&
    readState.value === 'ready',
);

const startLabel = computed(() => (running.value ? '运行中…' : '提取业务逻辑'));

function startAttributes() {
  void start(undefined, 'attributes');
}

const activeIndex = computed({
  get: () => activeSegment.value,
  set: (value: 'all' | number | string) => {
    activeSegment.value = value === 'all' ? 'all' : Number(value);
  },
});

function segmentStatusText(segment: ManualSegment): string {
  const run = runs.value[segment.index];
  if (!run) return '等待';
  if (run.status === 'running' && run.stage) return `正在${STAGE_LABEL[run.stage]}`;
  if (run.status === 'done') return '完成';
  if (run.status === 'error') return '失败';
  return '等待';
}

function tabCount(id: Tab): number | null {
  if (id === 'devices') return deviceRows.value.length;
  if (id === 'topology') return topologyRows.value.length;
  if (id === 'operations') return operationRows.value.length;
  return null;
}

function rawText(stage: ManualStage): string {
  return currentRun.value?.raw[stage] || '（本阶段没有输出）';
}

function rawLength(stage: ManualStage): number {
  return currentRun.value?.raw[stage]?.length ?? 0;
}
</script>

<template>
  <div class="mp-app mp-embedded">
    <main class="mp-main">
      <div class="mp-embedded-status">
        <span
          class="mp-chip"
          :class="healthError ? 'bad' : health?.configured ? 'ok' : 'warn'"
        >
          <ServerOff v-if="healthError" :size="13" />
          <CheckCircle2 v-else-if="health?.configured" :size="13" />
          <AlertTriangle v-else :size="13" />
          {{
            healthError
              ? '抽取服务不可用'
              : health
                ? health.configured
                  ? `DeepSeek 已配置 · ${health.model}`
                  : '未配置 API Key'
                : '检查服务中…'
          }}
        </span>
        <span class="mp-muted">上传操作规范后，点击「提取业务逻辑」依次生成设备、业务拓扑与业务逻辑；结果可复核并导出。</span>
      </div>

      <div class="mp-grid">
        <section ref="uploadCard" class="mp-card">
          <div class="mp-card-head">
            <div><Upload :size="16" /><h2>上传操作规范</h2></div>
            <div class="mp-card-head-actions">
              <button v-if="fileMeta" class="mp-text-btn" :disabled="running" @click="reset">更换文件</button>
              <button class="mp-btn" type="button" @click="uploadCollapsed = !uploadCollapsed">
                {{ uploadCollapsed ? '展开' : '收起' }}
              </button>
            </div>
          </div>

          <div v-show="!uploadCollapsed">
          <input
            id="manual-file-input"
            ref="fileInput"
            class="mp-file-input"
            type="file"
            accept=".pdf,.txt,.md,.markdown,application/pdf,text/plain,text/markdown"
            @change="onFileChange"
          />
          <div
            class="mp-dropzone-wrap"
            @dragover.prevent="dragging = true"
            @dragleave="dragging = false"
            @drop.prevent="onDrop"
          >
            <label class="mp-dropzone" :class="{ dragging }" for="manual-file-input">
              <Upload :size="24" />
              <b>拖入文件，或点击选择</b>
              <span>支持 PDF / TXT / Markdown，单个文件不超过 30 MB</span>
            </label>
          </div>
          <div class="mp-upload-actions">
            <button class="mp-btn" type="button" :disabled="running" @click="openFilePicker">
              <Upload :size="14" />读取文件
            </button>
          </div>

          <div v-if="readState === 'reading'" class="mp-inline-state">
            <LoaderCircle :size="15" class="mp-spin" />正在解析文档…
          </div>

          <div v-if="fileMeta" class="mp-file">
            <span class="mp-file-icon"><FileText :size="16" /></span>
            <div>
              <b>{{ fileMeta.name }}</b>
              <small>
                {{ formatNumber(Math.round(fileMeta.size / 1024)) }} KB ·
                {{ fileMeta.kind === 'pdf' ? `${fileMeta.pageCount} 页` : '纯文本' }}
                {{ pages.length ? ` · ${segments.length} 段` : '' }}
              </small>
            </div>
          </div>

          <div v-if="readState === 'error'" class="mp-hint bad">
            <XCircle :size="14" />{{ readError }}
          </div>
          <div v-for="warning in warnings" :key="warning" class="mp-hint">
            <AlertTriangle :size="14" />{{ warning }}
          </div>

          <div class="mp-options">
            <label>
              <span>每段页数</span>
              <input
                type="number"
                min="1"
                max="20"
                :value="options.pagesPerSegment"
                :disabled="running"
                @change="onPagesChange"
              />
            </label>
            <label>
              <span>每段字符上限</span>
              <input
                type="number"
                min="1000"
                max="30000"
                step="500"
                :value="options.maxChars"
                :disabled="running"
                @change="onMaxCharsChange"
              />
            </label>
            <template v-if="fileMeta?.kind === 'pdf'">
              <label>
                <span>页眉裁剪 %</span>
                <input
                  type="number"
                  min="0"
                  max="25"
                  :value="options.headerPct"
                  :disabled="running"
                  @change="onHeaderChange"
                />
              </label>
              <label>
                <span>页脚裁剪 %</span>
                <input
                  type="number"
                  min="0"
                  max="25"
                  :value="options.footerPct"
                  :disabled="running"
                  @change="onFooterChange"
                />
              </label>
            </template>
          </div>

          <button
            v-if="fileMeta?.kind === 'pdf' && file"
            class="mp-btn"
            :disabled="running || readState === 'reading'"
            @click="reparsePdf"
          >
            <RotateCcw :size="14" />按当前裁剪重新解析
          </button>

          <p class="mp-footnote">PDF 在浏览器本地解析，文件不会上传到服务器；只有分段文本会发送给模型。</p>
          </div>
        </section>

        <section ref="extractCard" class="mp-card">
          <div class="mp-card-head">
            <div><Sparkles :size="16" /><h2>分段抽取</h2></div>
            <div class="mp-card-head-actions">
              <span class="mp-muted">{{ segments.length ? `${segments.length} 个分段` : '等待文档' }}</span>
              <button class="mp-btn" type="button" @click="extractCollapsed = !extractCollapsed">
                {{ extractCollapsed ? '展开' : '收起' }}
              </button>
            </div>
          </div>

          <div v-show="!extractCollapsed">

          <div v-if="!health?.configured && !healthError" class="mp-hint">
            <AlertTriangle :size="14" />在项目根目录 <code>.env</code> 中写入
            <code>DEEPSEEK_API_KEY=sk-…</code> 后重启开发服务器。
          </div>
          <div v-if="healthError" class="mp-hint bad">
            <ServerOff :size="14" />无法读取抽取服务状态：{{ healthError }}
          </div>

          <div v-if="segments.length === 0" class="mp-placeholder">
            <FileText :size="26" />
            <b>还没有可抽取的分段</b>
            <span>上传操作规范后，将按页数与字符上限自动切分。</span>
          </div>

          <template v-else>
            <div class="mp-progress">
              <div class="mp-progress-head">
                <span>{{
                  running
                    ? '模型抽取中，请保持页面打开'
                    : completed === segments.length && completed > 0
                      ? '本轮全部完成'
                      : '准备就绪'
                }}</span>
                <b class="mono">{{ completed }} / {{ segments.length }}</b>
              </div>
              <div class="mp-bar"><i :style="{ width: `${Math.round(progress * 100)}%` }" /></div>
            </div>

            <div class="mp-run-actions">
              <button class="mp-btn primary" :disabled="!canStart" @click="startAttributes">
                <LoaderCircle v-if="running" :size="15" class="mp-spin" />
                <Play v-else :size="15" />{{ startLabel }}
              </button>
              <button v-if="running" class="mp-btn danger" @click="stop">
                <Square :size="13" />停止
              </button>
              <button
                v-if="!running && failed.length > 0"
                class="mp-btn"
                @click="start(failed)"
              >
                <RotateCcw :size="14" />重试失败分段（{{ failed.length }}）
              </button>
              <button
                v-if="!running && hasData"
                class="mp-btn ghost"
                @click="clearResults"
              >
                清空结果
              </button>
            </div>

            <div v-if="fatalError" class="mp-hint bad">
              <XCircle :size="14" />{{ fatalError }}
            </div>
            <div v-if="notice" class="mp-inline-state">
              <CheckCircle2 :size="14" />{{ notice }}
            </div>

            <ul class="mp-segments">
              <li
                v-for="segment in segments"
                :key="segment.index"
                class="mp-seg"
                :class="runs[segment.index]?.status ?? 'pending'"
                role="button"
                tabindex="0"
                title="点击查看分段原文"
                :aria-label="`查看分段 ${segment.index} 的原文`"
                @click="openSegment(segment)"
                @keydown.enter="openSegment(segment)"
                @keydown.space.prevent="openSegment(segment)"
              >
                <span class="mp-seg-index mono">{{ String(segment.index).padStart(2, '0') }}</span>
                <div class="mp-seg-main">
                  <b>
                    分段 {{ segment.index }}
                    <small>第 {{ segment.pageStart }}–{{ segment.pageEnd }} 页 · {{ formatNumber(segment.chars) }} 字</small>
                  </b>
                  <span class="mp-seg-status" :class="runs[segment.index]?.status ?? 'pending'">
                    {{ segmentStatusText(segment) }}
                  </span>
                  <em v-if="runs[segment.index]?.error">{{ runs[segment.index]?.error }}</em>
                </div>
                <div class="mp-seg-counts mono">
                  <template v-if="runs[segment.index]?.status === 'done'">
                    <span>设备 {{ runs[segment.index]?.devices.length }}</span>
                    <span>拓扑 {{ runs[segment.index]?.topology.length }}</span>
                    <span>逻辑 {{ runs[segment.index]?.logic.length }}</span>
                  </template>
                  <span v-else-if="runs[segment.index]?.status === 'running'">
                    {{
                      runs[segment.index]?.elapsedMs
                        ? `${Math.round((runs[segment.index]?.elapsedMs ?? 0) / 1000)} s`
                        : '…'
                    }}
                  </span>
                </div>
              </li>
            </ul>
          </template>
          </div>
        </section>
      </div>

      <section v-if="Object.keys(runs).length > 0" ref="resultsSection" id="manual-results" class="mp-card mp-results">
        <div class="mp-card-head">
          <div><FileText :size="16" /><h2>抽取结果</h2></div>
          <div class="mp-result-actions">
            <select v-model="activeIndex" aria-label="查看范围">
              <option value="all">全部（合并去重）</option>
              <option v-for="segment in segments" :key="segment.index" :value="segment.index">
                分段 {{ segment.index }} · 第 {{ segment.pageStart }}–{{ segment.pageEnd }} 页{{
                  runs[segment.index]?.status === 'error' ? '（失败）' : ''
                }}
              </option>
            </select>
            <button class="mp-btn" :disabled="!hasData" @click="exportJson">
              <FileJson :size="14" />导出 JSON
            </button>
            <button class="mp-btn" :disabled="!hasData" @click="exportMarkdown">
              <Download :size="14" />导出 Markdown
            </button>
            <button class="mp-btn" type="button" @click="resultsCollapsed = !resultsCollapsed">
              {{ resultsCollapsed ? '展开' : '收起' }}
            </button>
          </div>
        </div>

        <div v-show="!resultsCollapsed">
        <div class="mp-summary">
          <div><span>设备</span><b class="mono">{{ formatNumber(scope.devices) }}</b></div>
          <div><span>业务拓扑</span><b class="mono">{{ formatNumber(scope.topology) }}</b></div>
          <div><span>业务逻辑</span><b class="mono">{{ formatNumber(scope.operations) }}</b></div>
          <div><span>覆盖分段</span><b class="mono">{{ formatNumber(scope.sources) }}</b></div>
        </div>

        <div class="mp-tabs" role="tablist" aria-label="结果分类">
          <button
            v-for="item in TABS"
            :key="item.id"
            role="tab"
            :aria-selected="tab === item.id"
            :class="{ active: tab === item.id }"
            @click="tab = item.id"
          >
            {{ item.label }}<span v-if="tabCount(item.id) !== null">{{ tabCount(item.id) }}</span>
          </button>
        </div>
        <div v-if="modelName" class="mp-model">模型 <code>{{ modelName }}</code></div>

        <DevicesTable v-if="tab === 'devices'" :rows="deviceRows" />
        <TopologyTable v-else-if="tab === 'topology'" :rows="topologyRows" />
        <OperationTable v-else-if="tab === 'operations'" :rows="operationRows" />
        <template v-else>
          <div v-if="activeSegment === 'all'" class="mp-placeholder compact">
            <FileText :size="22" />
            <b>选择具体分段后查看原始输出</b>
            <span>合并视图只展示结构化结果。</span>
          </div>
          <div v-else class="mp-raw">
            <details v-for="stage in STAGES" :key="stage" :open="stage === 'logic'">
              <summary>
                {{ STAGE_LABEL[stage] }}
                <span>{{ rawLength(stage) ? `${formatNumber(rawLength(stage))} 字符` : '无输出' }}</span>
              </summary>
              <pre>{{ rawText(stage) }}</pre>
            </details>
          </div>
        </template>

        <div v-if="tab !== 'raw' && activeIssues.length > 0" class="mp-issues">
          <p v-for="item in activeIssues" :key="item.index">
            <AlertTriangle :size="13" />
            <span>分段 {{ item.index }}：{{ item.issues.join('；') }}</span>
          </p>
        </div>
        </div>
      </section>

      <aside class="mp-history-drawer" :class="{ open: historyOpen }">
        <div class="mp-history-drawer-head">
          <div class="mp-history-drawer-title">
            <History :size="16" />
            <h2>运行历史</h2>
            <span class="mp-muted">{{ historyRuns.length }} 次</span>
          </div>
          <div class="mp-history-drawer-actions">
            <button
              class="mp-btn"
              type="button"
              :disabled="historyLoading || historyOpening || deleting"
              @click="refreshHistory"
            >
              <RotateCcw :size="13" />{{ historyLoading ? '刷新中…' : '刷新' }}
            </button>
            <button
              class="mp-history-drawer-close"
              type="button"
              aria-label="收起运行历史"
              @click="historyOpen = false"
            >
              <X :size="16" />
            </button>
          </div>
        </div>
        <div class="mp-history-drawer-body">
          <div v-if="historyError" class="mp-hint bad">
            <XCircle :size="14" />{{ historyError }}
          </div>
          <div v-else-if="!historyRuns.length" class="mp-placeholder compact">
            <History :size="22" />
            <b>暂无历史运行</b>
            <span>完成一次操作规范解析后，历史记录会出现在这里。</span>
          </div>
          <ul v-else class="mp-run-list">
            <li
              v-for="item in historyRuns"
              :key="item.name"
              :class="{ active: historyName === item.name, confirming: deleteTarget === item.name }"
            >
              <div class="mp-run-main">
                <b>{{ item.source || item.name }}</b>
                <small>
                  {{ formatHistoryTime(item.updatedAt || item.createdAt) }} ·
                  {{ item.segmentCount }} 段 · 设备 {{ item.deviceCount }} /
                  拓扑 {{ item.topologyCount }} / 逻辑 {{ item.logicCount }}
                  <template v-if="item.model"> · {{ item.model }}</template>
                </small>
              </div>
              <div class="mp-run-actions">
                <button
                  v-if="deleteTarget !== item.name"
                  class="mp-btn"
                  type="button"
                  :disabled="running || historyOpening || deleting"
                  @click="openHistory(item.name)"
                >
                  {{ historyName === item.name ? '当前' : '查看' }}
                </button>
                <template v-if="deleteTarget === item.name">
                  <button
                    class="mp-btn danger"
                    type="button"
                    :disabled="deleting"
                    @click="removeHistory(item.name)"
                  >
                    {{ deleting ? '删除中…' : '确认删除' }}
                  </button>
                  <button
                    class="mp-btn"
                    type="button"
                    :disabled="deleting"
                    @click="deleteTarget = ''"
                  >
                    取消
                  </button>
                </template>
                <button
                  v-else
                  class="mp-btn danger"
                  type="button"
                  :disabled="running || historyOpening || deleting"
                  @click="deleteTarget = item.name"
                >
                  删除
                </button>
              </div>
            </li>
          </ul>
        </div>
      </aside>

      <div v-if="historyOpen" class="mp-history-backdrop" @click="historyOpen = false" />
      <button
        v-if="!historyOpen"
        class="mp-history-toggle"
        type="button"
        aria-label="展开运行历史"
        @click="historyOpen = true"
      >
        <History :size="16" />
        <span>运行历史</span>
        <em v-if="historyRuns.length">{{ historyRuns.length }}</em>
      </button>

      <nav class="mp-quick-nav" aria-label="页面导航">
        <button type="button" title="上传操作规范" @click="goUpload">上传</button>
        <button type="button" title="分段抽取" @click="goExtract">抽取</button>
        <button v-if="Object.keys(runs).length" type="button" title="抽取结果" @click="goResults">结果</button>
        <button type="button" title="运行历史" @click="historyOpen = true">历史</button>
      </nav>

      <Teleport to="body">
        <div v-if="previewSegment" class="mp-modal-backdrop" @click.self="closeSegment">
          <div
            class="mp-modal"
            role="dialog"
            aria-modal="true"
            :aria-label="`分段 ${previewSegment.index} 原文`"
          >
            <div class="mp-modal-head">
              <div>
                <b>分段 {{ previewSegment.index }}</b>
                <small>
                  第 {{ previewSegment.pageStart }}–{{ previewSegment.pageEnd }} 页 ·
                  {{ formatNumber(previewSegment.chars) }} 字
                </small>
              </div>
              <div class="mp-modal-actions">
                <div class="mp-modal-views">
                  <button
                    v-if="file && fileMeta?.kind === 'pdf'"
                    type="button"
                    :class="{ active: previewView === 'page' }"
                    @click="previewView = 'page'"
                  >
                    原版面
                  </button>
                  <button
                    type="button"
                    :class="{ active: previewView === 'formatted' }"
                    @click="previewView = 'formatted'"
                  >
                    排版文本
                  </button>
                  <button
                    type="button"
                    :class="{ active: previewView === 'raw' }"
                    @click="previewView = 'raw'"
                  >
                    原文
                  </button>
                </div>
                <button class="mp-modal-close" type="button" aria-label="关闭" @click="closeSegment">
                  <X :size="16" />
                </button>
              </div>
            </div>
            <div class="mp-modal-body">
              <SegmentPages
                v-if="previewView === 'page' && file && fileMeta?.kind === 'pdf'"
                :file="file"
                :page-start="previewSegment.pageStart"
                :page-end="previewSegment.pageEnd"
              />
              <div v-else-if="previewView === 'formatted'" class="mp-preview" v-html="previewHtml" />
              <pre v-else class="mp-preview-raw">{{ previewSegment.text }}</pre>
            </div>
            <div class="mp-modal-foot">
              原版面直接渲染 PDF 页面；排版文本按标题、段落、表格和公式整理；原文保留提取文本的换行。
            </div>
          </div>
        </div>
      </Teleport>
    </main>
  </div>
</template>
