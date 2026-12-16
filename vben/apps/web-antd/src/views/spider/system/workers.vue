<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';

import { Button, Empty, Spin, Tag } from 'ant-design-vue';

import { systemApi } from '#/api/spider';

defineOptions({ name: 'WorkerList' });

/** 兼容后端直出 JSON 与 axios 原始响应两种返回 */
function unwrap(res: any) {
  if (res && typeof res === 'object' && 'config' in res && 'status' in res && 'data' in res) {
    return res.data;
  }
  return res;
}

const workers = ref<any[]>([]);
const loading = ref(false);
const failed = ref(false);
const updatedAt = ref('');
let timer: any = null;

const online = computed(() => workers.value.filter((w) => w.status === 'online').length);
const runningTotal = computed(() =>
  workers.value.reduce((sum, w) => sum + Number(w.running ?? 0), 0),
);
const concurrencyTotal = computed(() =>
  workers.value.reduce((sum, w) => sum + Number(w.concurrency ?? 0), 0),
);

function num(value: any) {
  const n = Number(value ?? 0);
  return Number.isFinite(n) ? n : 0;
}

function cpuOf(w: any) {
  return num(w?.load?.cpu);
}

function memOf(w: any) {
  return num(w?.load?.mem ?? w?.load?.memory);
}

function barTone(value: number) {
  if (value >= 85) return 'var(--sp-status-error)';
  if (value >= 60) return 'var(--sp-status-pending)';
  return 'var(--sp-status-success)';
}

function pad(n: number) {
  return String(n).padStart(2, '0');
}

function parseTime(value: any) {
  if (!value) return Number.NaN;
  const raw = String(value);
  const iso = /([zZ]|[+-]\d{2}:?\d{2})$/.test(raw) ? raw : `${raw.replace(' ', 'T')}Z`;
  return new Date(iso).getTime();
}

function formatTime(value: any) {
  const t = parseTime(value);
  if (Number.isNaN(t)) return value ? String(value) : '—';
  const d = new Date(t);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

function ago(value: any) {
  if (!value) return '从未心跳';
  const t = parseTime(value);
  if (Number.isNaN(t)) return '—';
  const diff = Date.now() - t;
  if (diff < 0) return '刚刚';
  const sec = Math.floor(diff / 1000);
  if (sec < 60) return `${sec} 秒前`;
  const min = Math.floor(sec / 60);
  if (min < 60) return `${min} 分钟前`;
  const hour = Math.floor(min / 60);
  if (hour < 24) return `${hour} 小时前`;
  return `${Math.floor(hour / 24)} 天前`;
}

async function load(silent = false) {
  if (!silent) loading.value = true;
  try {
    const res: any = unwrap(await systemApi.workers());
    workers.value = Array.isArray(res) ? res : (res?.items ?? []);
    failed.value = false;
    updatedAt.value = new Date().toLocaleTimeString('zh-CN');
  } catch {
    failed.value = true;
  } finally {
    loading.value = false;
  }
}

onMounted(() => {
  load();
  timer = setInterval(() => load(true), 5000);
});

onBeforeUnmount(() => {
  if (timer) clearInterval(timer);
});
</script>

<template>
  <div class="workers spider-page">
    <div class="head">
      <div class="head-left">
        <h1>执行节点</h1>
        <p>分布式执行节点 · 5 秒心跳刷新 · 并发与负载实时观测</p>
      </div>
      <div class="head-right">
        <div class="stat">
          <span>在线</span>
          <b :class="{ ok: online > 0 }">{{ online }}<em>/{{ workers.length }}</em></b>
        </div>
        <div class="stat">
          <span>运行中</span>
          <b>{{ runningTotal }}</b>
        </div>
        <div class="stat">
          <span>总并发</span>
          <b>{{ concurrencyTotal }}</b>
        </div>
        <div class="chips">
          <span class="chip" :class="{ live: !failed }">
            <i></i>{{ failed ? '心跳中断' : '自动刷新 5s' }}
          </span>
          <span v-if="updatedAt" class="chip">{{ updatedAt }}</span>
        </div>
        <Button size="small" :loading="loading" @click="load()">立即刷新</Button>
      </div>
    </div>

    <Spin :spinning="loading && workers.length === 0">
      <div v-if="workers.length === 0 && !loading" class="empty">
        <Empty description="还没有 Worker 注册，启动 worker 进程后会自动出现" />
      </div>
      <div v-else class="grid">
        <div v-for="w in workers" :key="w.id" class="node" :class="{ off: w.status !== 'online' }">
          <div class="node-head">
            <div class="node-title">
              <span class="dot" :class="w.status === 'online' ? 'on' : 'off'"></span>
              <div class="node-name" :title="w.name">{{ w.name || String(w.id ?? '').slice(0, 8) }}</div>
            </div>
            <Tag :color="w.status === 'online' ? 'green' : 'default'">{{ w.status || 'unknown' }}</Tag>
          </div>

          <div class="node-host mono" :title="w.hostname">{{ w.hostname || '—' }}</div>

          <div class="metrics">
            <div class="metric-row">
              <span class="metric-label">并发占用</span>
              <span class="metric-value">{{ num(w.running) }} / {{ num(w.concurrency) }}</span>
            </div>
            <div class="track">
              <div
                class="fill"
                :style="{
                  width: `${Math.min(100, (num(w.running) / Math.max(1, num(w.concurrency))) * 100)}%`,
                  background: 'linear-gradient(90deg, var(--sp-accent), var(--sp-accent-2))',
                }"
              ></div>
            </div>

            <div class="metric-row">
              <span class="metric-label">CPU</span>
              <span class="metric-value">{{ cpuOf(w).toFixed(1) }}%</span>
            </div>
            <div class="track">
              <div
                class="fill"
                :style="{ width: `${Math.min(100, cpuOf(w))}%`, background: barTone(cpuOf(w)) }"
              ></div>
            </div>

            <div class="metric-row">
              <span class="metric-label">内存</span>
              <span class="metric-value">{{ memOf(w).toFixed(1) }}%</span>
            </div>
            <div class="track">
              <div
                class="fill"
                :style="{ width: `${Math.min(100, memOf(w))}%`, background: barTone(memOf(w)) }"
              ></div>
            </div>
          </div>

          <div class="caps">
            <Tag v-for="cap in w.capabilities ?? []" :key="cap" color="blue">{{ cap }}</Tag>
            <span v-if="!(w.capabilities ?? []).length" class="cell-sub">未上报能力</span>
          </div>

          <div class="node-foot">
            <span class="cell-sub">最后心跳 {{ ago(w.last_heartbeat) }}</span>
            <span class="cell-sub mono">{{ formatTime(w.last_heartbeat) }}</span>
          </div>
        </div>
      </div>
    </Spin>
  </div>
</template>

<style scoped>
.workers {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 4px 4px 24px;
}

.head {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  align-items: center;
  justify-content: space-between;
  padding: 20px 24px;
  background: var(--sp-hero-bg);
  border: 1px solid var(--sp-hero-border);
  border-radius: 20px;
  box-shadow: var(--sp-shadow-strong);
}

.head h1 {
  margin: 0;
  font-size: 22px;
  font-weight: 700;
  letter-spacing: 0.04em;
  color: var(--sp-text);
}

.head p {
  margin: 6px 0 0;
  font-size: 12px;
  color: var(--sp-text-2);
}

.head-right {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: center;
}

.stat {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 76px;
  padding: 8px 14px;
  background: var(--sp-chip-bg);
  border: 1px solid var(--sp-chip-border);
  border-radius: 12px;
}

.stat span {
  font-size: 11px;
  color: var(--sp-muted);
}

.stat b {
  font-size: 18px;
  color: var(--sp-text);
}

.stat b.ok {
  color: var(--sp-status-success);
}

.stat em {
  font-size: 11px;
  font-style: normal;
  color: var(--sp-muted);
}

.chips {
  display: flex;
  gap: 8px;
}

.chip {
  display: inline-flex;
  gap: 6px;
  align-items: center;
  padding: 4px 10px;
  font-size: 11px;
  color: var(--sp-text-2);
  background: var(--sp-chip-bg);
  border: 1px solid var(--sp-chip-border);
  border-radius: 999px;
}

.chip i {
  width: 6px;
  height: 6px;
  background: var(--sp-status-error);
  border-radius: 50%;
}

.chip.live i {
  background: var(--sp-status-success);
  box-shadow: 0 0 10px var(--sp-status-success);
}

.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
  gap: 16px;
}

.node {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 18px 20px;
  background: var(--sp-surface);
  border: 1px solid var(--sp-border);
  border-radius: 16px;
  box-shadow: var(--sp-shadow);
  transition: border-color 0.18s ease, transform 0.18s ease;
}

.node:hover {
  border-color: var(--sp-accent);
  transform: translateY(-2px);
}

.node.off {
  opacity: 0.72;
}

.node-head {
  display: flex;
  gap: 10px;
  align-items: center;
  justify-content: space-between;
}

.node-title {
  display: flex;
  gap: 8px;
  align-items: center;
  min-width: 0;
}

.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}

.dot.on {
  background: var(--sp-status-success);
  box-shadow: 0 0 10px var(--sp-status-success);
}

.dot.off {
  background: var(--sp-muted-2);
}

.node-name {
  overflow: hidden;
  font-size: 14px;
  font-weight: 600;
  color: var(--sp-text);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.node-host {
  font-size: 11px;
  color: var(--sp-accent-2);
}

.metrics {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.metric-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 11px;
}

.metric-label {
  color: var(--sp-muted);
}

.metric-value {
  font-family: ui-monospace, monospace;
  color: var(--sp-text-2);
}

.track {
  height: 6px;
  overflow: hidden;
  background: var(--sp-surface-3);
  border-radius: 999px;
}

.fill {
  height: 100%;
  border-radius: 999px;
  transition: width 0.4s ease;
}

.caps {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  min-height: 22px;
}

.node-foot {
  display: flex;
  gap: 10px;
  align-items: center;
  justify-content: space-between;
  padding-top: 8px;
  border-top: 1px dashed var(--sp-border);
}

.cell-sub {
  font-size: 11px;
  color: var(--sp-muted);
}

.mono {
  font-family: ui-monospace, monospace;
}

.empty {
  padding: 40px 0;
  background: var(--sp-surface);
  border: 1px solid var(--sp-border);
  border-radius: 16px;
  box-shadow: var(--sp-shadow);
}

.workers :deep(.ant-empty-description) {
  color: var(--sp-muted);
}
</style>
