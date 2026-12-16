<script setup lang="ts">
import type { WebNode } from '../types';
import type { Camera, SceneNode, SceneTheme } from './spatial-web';

import { computed, onActivated, onBeforeUnmount, onDeactivated, onMounted, ref, watch } from 'vue';

import { SpatialWebScene } from './spatial-web';

const props = withDefaults(defineProps<{
  active?: boolean;
  height?: number;
  intensity?: number;
  nodes?: WebNode[];
  title?: string;
}>(), { active: undefined, height: 520, intensity: 0.9, nodes: () => [], title: '实时采集拓扑' });

const rootRef = ref<HTMLElement>();
const canvasRef = ref<HTMLCanvasElement>();
const screenNodes = ref<SceneNode[]>([]);
const mode = ref<'2d' | '3d'>('3d');
const autoOrbit = ref(true);
const reducedMotion = ref(false);
const selectedId = ref('');
const dragging = ref(false);
const zoomLabel = ref('100%');
const isActive = computed(() => props.active ?? props.nodes.some((node) => node.status === 'running'));
const selectedNode = computed(() => props.nodes.find((node) => node.id === selectedId.value));
const runningCount = computed(() => props.nodes.filter((node) => node.status === 'running').length);
const errorCount = computed(() => props.nodes.filter((node) => node.status === 'error').length);
const statusLabels: Record<string, string> = { idle: '待机', running: '运行中', success: '正常', pending: '等待调度', error: '异常' };
const symbols: Record<string, string> = { queue: '≋', schedule: '◷', scheduler: '◷', worker: '⬡', workers: '⬡', http: '↗', browser: '▣', parse: '⌘', clean: '◇', store: '▤', notify: '⌁' };

let scene: SpatialWebScene | undefined;
let resizeObserver: ResizeObserver | undefined;
let themeObserver: MutationObserver | undefined;
let visibilityObserver: IntersectionObserver | undefined;
let media: MediaQueryList | undefined;
let raf = 0;
let visible = true;
let activated = true;
let disposed = false;
let lastFrame = 0;
let elapsed = 0;
let dpr = 1;
let theme: SceneTheme;
let gesture: { pointer: number; x: number; y: number; yaw: number; pitch: number } | undefined;
const target: Camera = { yaw: -0.24, pitch: 0.78, zoom: 1 };

function readTheme() {
  const css = getComputedStyle(document.documentElement);
  const dark = document.documentElement.classList.contains('dark');
  const pick = (key: string, fallback: string) => css.getPropertyValue(key).trim() || fallback;
  theme = {
    dark,
    accent: pick('--sp-scene-violet', dark ? '#9c7bff' : '#7451d6'),
    cyan: pick('--sp-scene-cyan', dark ? '#48dffc' : '#087ca7'),
    text: pick('--sp-text', dark ? '#e5edf9' : '#1e293b'),
    background: pick('--sp-scene-bg', dark ? '#070e1e' : '#f4f8ff'),
    status: {
      idle: pick('--sp-status-idle', '#94a3b8'),
      running: pick('--sp-status-running', '#38bdf8'),
      pending: pick('--sp-status-pending', '#fbbf24'),
      success: pick('--sp-status-success', '#34d399'),
      error: pick('--sp-status-error', '#fb7185'),
    },
  };
  if (scene) scene.theme = theme;
}

function resize() {
  const canvas = canvasRef.value;
  const root = rootRef.value;
  if (!canvas || !root || !scene || !root.clientWidth) return;
  const width = root.clientWidth;
  const height = Math.max(360, props.height);
  dpr = Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = Math.round(width * dpr);
  canvas.height = Math.round(height * dpr);
  scene.viewport = { width, height, unit: Math.min(width * 0.29, height * 0.43, 320) };
  lastFrame = 0;
}

function frame(now: number) {
  raf = 0;
  if (!scene || !activated || !visible || document.hidden || disposed) return;
  if (lastFrame && now - lastFrame < 1000 / 30) {
    raf = requestAnimationFrame(frame);
    return;
  }
  const dt = lastFrame ? Math.min((now - lastFrame) / 1000, 0.1) : 1 / 30;
  lastFrame = now;
  if (!reducedMotion.value) elapsed += dt;
  if (autoOrbit.value && mode.value === '3d' && !dragging.value && !reducedMotion.value) target.yaw += dt * 0.035;
  const smoothing = Math.min(1, dt * 9);
  scene.camera.yaw += (target.yaw - scene.camera.yaw) * smoothing;
  scene.camera.pitch += (target.pitch - scene.camera.pitch) * smoothing;
  scene.camera.zoom += (target.zoom - scene.camera.zoom) * smoothing;
  scene.nodes = props.nodes;
  scene.active = isActive.value;
  scene.selected = selectedId.value;
  scene.reducedMotion = reducedMotion.value;
  scene.intensity = props.intensity;
  const ctx = canvasRef.value?.getContext('2d');
  if (ctx) {
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    screenNodes.value = scene.draw(reducedMotion.value ? 0 : elapsed);
  }
  raf = requestAnimationFrame(frame);
}

function resume() {
  if (!raf && scene && activated && visible && !document.hidden && !disposed) {
    lastFrame = 0;
    raf = requestAnimationFrame(frame);
  }
}

function pause() {
  cancelAnimationFrame(raf);
  raf = 0;
  endOrbit();
}

function documentVisibility() {
  if (document.hidden) pause();
  else resume();
}

function readMotion() {
  reducedMotion.value = media?.matches ?? false;
  if (reducedMotion.value) autoOrbit.value = false;
}

function startOrbit(event: PointerEvent) {
  if (event.button !== 0 || mode.value !== '3d') return;
  gesture = { pointer: event.pointerId, x: event.clientX, y: event.clientY, yaw: target.yaw, pitch: target.pitch };
  dragging.value = true;
  autoOrbit.value = false;
  canvasRef.value?.setPointerCapture(event.pointerId);
}

function moveOrbit(event: PointerEvent) {
  if (!gesture || gesture.pointer !== event.pointerId) return;
  target.yaw = gesture.yaw + (event.clientX - gesture.x) * 0.006;
  target.pitch = Math.max(0.25, Math.min(1.35, gesture.pitch + (event.clientY - gesture.y) * 0.004));
}

function endOrbit() {
  if (gesture && canvasRef.value?.hasPointerCapture(gesture.pointer)) canvasRef.value.releasePointerCapture(gesture.pointer);
  gesture = undefined;
  dragging.value = false;
}

function resetView() {
  endOrbit();
  target.yaw = mode.value === '3d' ? -0.24 : 0;
  target.pitch = mode.value === '3d' ? 0.78 : Math.PI / 2;
  target.zoom = 1;
  zoomLabel.value = '100%';
}

function setMode(value: '2d' | '3d') {
  mode.value = value;
  if (value === '2d') autoOrbit.value = false;
  resetView();
}

function zoom(amount: number) {
  target.zoom = Math.min(1.4, Math.max(0.6, target.zoom + amount));
  zoomLabel.value = `${Math.round(target.zoom * 100)}%`;
}

function onWheel(event: WheelEvent) {
  if (!event.ctrlKey && !event.metaKey) return;
  event.preventDefault();
  zoom(event.deltaY > 0 ? -0.06 : 0.06);
}

function onKey(event: KeyboardEvent) {
  const directions: Record<string, [number, number]> = { ArrowLeft: [-0.12, 0], ArrowRight: [0.12, 0], ArrowUp: [0, 0.08], ArrowDown: [0, -0.08] };
  const delta = directions[event.key];
  if (delta && mode.value === '3d') {
    event.preventDefault();
    autoOrbit.value = false;
    target.yaw += delta[0];
    target.pitch = Math.max(0.25, Math.min(1.35, target.pitch + delta[1]));
  } else if (event.key === 'Home') resetView();
  else if (event.key === '+' || event.key === '=') zoom(0.1);
  else if (event.key === '-') zoom(-0.1);
}

function nodeStyle(node: SceneNode) {
  const selected = selectedId.value === node.id;
  return {
    left: `${node.x}px`, top: `${node.y - 22 * node.scale}px`,
    '--node-color': node.color,
    zIndex: selected ? 15 : Math.round(10 - node.depth * 2),
  };
}

onMounted(() => {
  readTheme();
  const ctx = canvasRef.value?.getContext('2d');
  if (!ctx) return;
  scene = new SpatialWebScene(ctx, theme);
  media = window.matchMedia('(prefers-reduced-motion: reduce)');
  readMotion();
  media.addEventListener('change', readMotion);
  resizeObserver = new ResizeObserver(resize);
  if (rootRef.value) resizeObserver.observe(rootRef.value);
  themeObserver = new MutationObserver(readTheme);
  themeObserver.observe(document.documentElement, { attributeFilter: ['class', 'style'] });
  visibilityObserver = new IntersectionObserver(([entry]) => {
    visible = entry?.isIntersecting ?? false;
    if (visible) resume();
    else pause();
  });
  if (rootRef.value) visibilityObserver.observe(rootRef.value);
  document.addEventListener('visibilitychange', documentVisibility);
  resize();
  resume();
});

onActivated(() => { activated = true; resume(); });
onDeactivated(() => { activated = false; pause(); });
onBeforeUnmount(() => {
  disposed = true;
  pause();
  resizeObserver?.disconnect();
  themeObserver?.disconnect();
  visibilityObserver?.disconnect();
  media?.removeEventListener('change', readMotion);
  document.removeEventListener('visibilitychange', documentVisibility);
});
watch(() => props.height, resize);
watch(() => props.nodes, () => {
  if (selectedId.value && !props.nodes.some((node) => node.id === selectedId.value)) selectedId.value = '';
}, { deep: true });
</script>

<template>
  <div ref="rootRef" class="spider-web-wrap" :class="{ 'is-dragging': dragging, 'is-active': isActive }" :style="{ height: `${Math.max(360, height)}px` }" :data-view="mode" :data-active="isActive">
    <canvas ref="canvasRef" class="spider-web-canvas" tabindex="0" role="img" :aria-label="`${title}，${nodes.length} 个节点。可用方向键旋转，Home 复位，加减键缩放。`" @pointerdown="startOrbit" @pointermove="moveOrbit" @pointerup="endOrbit" @pointercancel="endOrbit" @lostpointercapture="endOrbit" @dblclick="resetView" @wheel="onWheel" @keydown="onKey"></canvas>
    <div class="scene-vignette"></div>
    <div class="spider-web-caption"><span class="caption-icon">⌘</span><div><span class="scene-eyebrow">{{ mode === '3d' ? '立体采集网络' : '平面拓扑视图' }}</span><h3>{{ title }}</h3></div><span class="scene-state" :class="{ active: isActive }"><i></i>{{ isActive ? '采集中' : '待机' }}</span></div>
    <div class="scene-tools" aria-label="拓扑视角控制">
      <div class="view-switch"><button :class="{ selected: mode === '3d' }" :aria-pressed="mode === '3d'" @click="setMode('3d')">3D</button><button :class="{ selected: mode === '2d' }" :aria-pressed="mode === '2d'" @click="setMode('2d')">2D</button></div>
      <button class="orbit-button" :disabled="mode === '2d' || reducedMotion" :class="{ selected: autoOrbit }" :aria-pressed="autoOrbit" @click="autoOrbit = !autoOrbit">{{ autoOrbit ? '◌ 环绕中' : '◌ 自动环绕' }}</button>
      <button title="重置视角" aria-label="重置拓扑视角" @click="resetView">⟲</button>
    </div>
    <div class="node-labels">
      <button v-for="node in screenNodes" :key="node.id" class="scene-node" :class="{ selected: selectedId === node.id, running: node.status === 'running', error: node.status === 'error' }" :style="nodeStyle(node)" :aria-label="`${node.label}，${statusLabels[node.status ?? 'idle']}，${node.value ?? ''}`" :aria-pressed="selectedId === node.id" @click.stop="selectedId = selectedId === node.id ? '' : node.id">
        <span class="node-symbol">{{ symbols[node.id] ?? '◇' }}</span><span class="node-copy"><strong>{{ node.label }}</strong><small>{{ node.value ?? statusLabels[node.status ?? 'idle'] }}</small></span><i></i>
      </button>
    </div>
    <div class="core-caption"><span>采集核心</span><small>{{ isActive ? `${runningCount} 个活跃节点` : '等待任务接入' }}</small></div>
    <div v-if="!nodes.length" class="no-nodes">暂无拓扑节点，等待监控数据</div>
    <div v-if="selectedNode" class="node-inspector" role="status"><div><span class="inspector-dot" :style="{ background: theme?.status[selectedNode.status ?? 'idle'] }"></span><strong>{{ selectedNode.label }}</strong><button aria-label="关闭节点详情" @click="selectedId = ''">×</button></div><dl><dt>运行状态</dt><dd>{{ statusLabels[selectedNode.status ?? 'idle'] }}</dd><dt>当前指标</dt><dd>{{ selectedNode.value ?? '暂无指标' }}</dd><dt>节点标识</dt><dd>{{ selectedNode.id }}</dd></dl></div>
    <div class="scene-footer"><div class="scene-legend"><span><i class="status-running"></i>运行 {{ runningCount }}</span><span><i class="status-error"></i>异常 {{ errorCount }}</span><span class="node-total">{{ nodes.length }} 节点</span></div><div class="scene-zoom"><button aria-label="缩小拓扑" @click="zoom(-0.1)">−</button><span>{{ zoomLabel }}</span><button aria-label="放大拓扑" @click="zoom(0.1)">＋</button></div></div>
    <div class="scene-help">{{ mode === '3d' ? '拖动画布旋转视角' : '平面总览' }}<span>·</span>Ctrl + 滚轮缩放<span>·</span>点击节点查看详情</div>
  </div>
</template>

<style scoped>
.spider-web-wrap { position: relative; width: 100%; overflow: hidden; isolation: isolate; color: var(--sp-text); background: var(--sp-scene-bg); border: 1px solid var(--sp-scene-border); border-radius: 18px; box-shadow: var(--sp-shadow); }
.spider-web-wrap::after { content: ''; position: absolute; z-index: 2; inset: 0; border-radius: inherit; pointer-events: none; box-shadow: inset 0 1px 0 var(--sp-scene-highlight); }
.spider-web-canvas { display: block; width: 100%; height: 100%; cursor: grab; touch-action: pan-y; }
.spider-web-canvas:focus-visible { outline: 2px solid var(--sp-scene-cyan); outline-offset: -4px; border-radius: inherit; }
.is-dragging .spider-web-canvas { cursor: grabbing; touch-action: none; }
[data-view='2d'] .spider-web-canvas { cursor: default; }
.scene-vignette { position: absolute; inset: 0; pointer-events: none; background: radial-gradient(ellipse at 50% 55%, transparent 38%, var(--sp-scene-vignette) 100%); }
.spider-web-caption { position: absolute; z-index: 20; top: 22px; left: 24px; display: flex; align-items: center; gap: 12px; pointer-events: none; }
.caption-icon { display: grid; width: 38px; height: 38px; place-items: center; border: 1px solid var(--sp-scene-border); background: var(--sp-scene-glass); color: var(--sp-scene-cyan); border-radius: 11px; font-size: 25px; box-shadow: 0 0 24px var(--sp-accent-soft); }
.scene-eyebrow { color: var(--sp-scene-cyan); font-size: 9px; letter-spacing: .14em; }
.spider-web-caption h3 { margin: 5px 0 0; color: var(--sp-text); font-size: 14px; font-weight: 600; letter-spacing: .04em; }
.scene-state { display: inline-flex; align-items: center; gap: 6px; margin-left: 8px; padding: 4px 9px; border: 1px solid var(--sp-scene-border); border-radius: 20px; color: var(--sp-muted); font-size: 10px; }
.scene-state i { width: 5px; height: 5px; background: var(--sp-status-idle); border-radius: 50%; }
.scene-state.active { color: var(--sp-status-running); }
.scene-state.active i { background: var(--sp-status-running); box-shadow: 0 0 10px var(--sp-status-running); }
.scene-tools { position: absolute; z-index: 20; right: 20px; top: 78px; display: flex; align-items: center; gap: 7px; }
.scene-tools button, .scene-zoom button { display: inline-flex; align-items: center; justify-content: center; padding: 6px 9px; border: 1px solid var(--sp-scene-border); border-radius: 7px; background: var(--sp-scene-glass); backdrop-filter: blur(12px); color: var(--sp-muted); font: inherit; font-size: 10px; cursor: pointer; transition: color .2s, border-color .2s, background .2s; }
.scene-tools button:hover, .scene-tools button.selected, .scene-zoom button:hover { color: var(--sp-scene-cyan); border-color: var(--sp-scene-cyan); background: var(--sp-accent-soft); }
.scene-tools button:disabled { opacity: .4; cursor: default; }
.view-switch { display: flex; padding: 2px; border: 1px solid var(--sp-scene-border); border-radius: 8px; background: var(--sp-scene-glass); }
.view-switch button { border: 0; background: transparent; padding: 4px 9px; border-radius: 5px; }
.view-switch button.selected { background: var(--sp-accent-soft); }
.node-labels { position: absolute; inset: 0; pointer-events: none; }
.scene-node { position: absolute; display: flex; align-items: center; gap: 7px; min-width: 106px; max-width: 146px; padding: 8px 10px; transform: translate(-50%, -100%); border: 1px solid var(--sp-scene-border); border-radius: 9px; background: var(--sp-scene-glass); color: var(--sp-text); box-shadow: 0 4px 18px var(--sp-scene-shadow); backdrop-filter: blur(10px); font: inherit; text-align: left; white-space: nowrap; cursor: pointer; pointer-events: auto; transition: background .15s, border-color .15s, box-shadow .15s; }
.scene-node::after { content: ''; position: absolute; bottom: -7px; left: 50%; height: 6px; width: 1px; background: var(--node-color); opacity: .7; }
.scene-node:hover, .scene-node.selected { border-color: var(--node-color); background: var(--sp-scene-node-hover); box-shadow: 0 0 20px color-mix(in srgb, var(--node-color) 15%, transparent); }
.scene-node.running { border-color: color-mix(in srgb, var(--node-color) 55%, transparent); }
.scene-node.error { border-color: color-mix(in srgb, var(--node-color) 40%, transparent); }
.node-symbol { font-size: 19px; line-height: 1; color: var(--node-color); }
.node-copy { flex: 1; min-width: 0; }
.node-copy strong { display: block; overflow: hidden; font-size: 11px; font-weight: 550; text-overflow: ellipsis; }
.node-copy small { display: block; margin-top: 5px; overflow: hidden; color: var(--sp-muted); font-size: 9px; text-overflow: ellipsis; }
.scene-node > i { width: 4px; height: 4px; align-self: flex-start; margin-top: 2px; border-radius: 50%; background: var(--node-color); box-shadow: 0 0 6px var(--node-color); }
.core-caption { position: absolute; left: 50%; top: 65%; display: flex; flex-direction: column; align-items: center; gap: 5px; transform: translateX(-50%); pointer-events: none; }
.core-caption > span { color: var(--sp-scene-cyan); font-size: 11px; font-weight: 550; letter-spacing: .24em; text-shadow: 0 0 16px var(--sp-scene-cyan); }
.core-caption small { color: var(--sp-muted); font-size: 9px; letter-spacing: .08em; }
.scene-footer { position: absolute; bottom: 44px; left: 22px; right: 22px; display: flex; align-items: center; justify-content: space-between; pointer-events: none; }
.scene-legend { display: flex; gap: 14px; color: var(--sp-muted); font-size: 10px; }
.scene-legend > span { display: flex; align-items: center; gap: 6px; }
.scene-legend i { width: 5px; height: 5px; border-radius: 50%; }
.status-running { background: var(--sp-status-running); box-shadow: 0 0 7px var(--sp-status-running); }
.status-error { background: var(--sp-status-error); }
.node-total { padding-left: 14px; border-left: 1px solid var(--sp-scene-border); font-variant-numeric: tabular-nums; }
.scene-zoom { display: flex; gap: 7px; align-items: center; pointer-events: auto; }
.scene-zoom > span { min-width: 34px; color: var(--sp-muted); font: 10px ui-monospace, monospace; text-align: center; }
.scene-zoom button { padding: 4px 8px; font-size: 12px; }
.scene-help { position: absolute; bottom: 17px; left: 22px; right: 22px; display: flex; gap: 9px; color: var(--sp-muted-2); font-size: 9px; pointer-events: none; }
.scene-help span { opacity: .5; }
.node-inspector { position: absolute; z-index: 30; left: 20px; bottom: 94px; width: 210px; padding: 13px 15px; border: 1px solid var(--sp-scene-border); border-radius: 11px; background: var(--sp-scene-node-hover); box-shadow: var(--sp-shadow); backdrop-filter: blur(18px); }
.node-inspector > div { display: flex; gap: 8px; align-items: center; color: var(--sp-text); font-size: 12px; }
.inspector-dot { width: 6px; height: 6px; border-radius: 50%; }
.node-inspector button { border: 0; background: transparent; color: var(--sp-muted); margin-left: auto; cursor: pointer; font-size: 16px; }
.node-inspector dl { display: grid; grid-template-columns: auto 1fr; gap: 10px; margin: 14px 0 0; font-size: 10px; }
.node-inspector dt { color: var(--sp-muted); }
.node-inspector dd { color: var(--sp-text-2); text-align: right; margin: 0; overflow-wrap: anywhere; }
.no-nodes { position: absolute; top: 40%; left: 0; right: 0; text-align: center; color: var(--sp-muted); font-size: 12px; }
@media (max-width: 700px) {
  .spider-web-caption { left: 16px; top: 17px; gap: 8px; }
  .caption-icon { width: 30px; height: 30px; font-size: 21px; }
  .spider-web-caption h3 { font-size: 12px; }
  .scene-state { margin-left: 0; }
  .scene-tools { right: 14px; top: 72px; gap: 4px; }
  .scene-node { min-width: 84px; gap: 5px; padding: 6px 7px; }
  .node-symbol { display: none; }
  .node-copy strong { font-size: 10px; }
  .scene-help { font-size: 8px; gap: 5px; }
  .scene-legend { gap: 8px; font-size: 9px; }
}
@media (prefers-reduced-motion: reduce) { * { transition: none !important; } }
</style>
