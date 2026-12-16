<script setup lang="ts">
import { computed, onActivated, onBeforeUnmount, onDeactivated, onMounted, ref } from 'vue';
import { Button, Modal, Segmented, message } from 'ant-design-vue';
import { geoApi, type Traffic } from './api';
import Globe from './globe.vue';
import OriginSettings from './origin-settings.vue';

defineOptions({ name: 'GeoScreen' });
const container = ref<HTMLDivElement>();
const minutes = ref(1440);
const loading = ref(false);
const error = ref(false);
const data = ref<Traffic>();
const settings = ref(false);
const options = [{ label: '24小时', value: 1440 }, { label: '12小时', value: 720 },
  { label: '6小时', value: 360 }, { label: '1小时', value: 60 }, { label: '30分钟', value: 30 }];
const origin = computed(() => data.value?.origin ?? { name: '北京', latitude: 39.9041666667, longitude: 116.4075 });
const destinations = computed(() => data.value?.points.slice(0, 7) ?? []);
let timer: ReturnType<typeof setInterval> | undefined;
let request = 0;
async function load() {
  const id = ++request;
  loading.value = true;
  try {
    const result = await geoApi.traffic(minutes.value);
    if (id === request) { data.value = result; error.value = false; }
  } catch { if (id === request) error.value = true; }
  finally { if (id === request) loading.value = false; }
}
function start() {
  if (timer) return;
  void load(); timer = setInterval(() => { if (!document.hidden && !loading.value) void load(); }, 60_000);
}
function stop() { clearInterval(timer); timer = undefined; request++; loading.value = false; }
async function fullscreen() {
  try { if (document.fullscreenElement) await document.exitFullscreen(); else await container.value?.requestFullscreen(); }
  catch { message.warning('当前浏览器不允许全屏'); }
}
onMounted(start); onActivated(start); onDeactivated(stop); onBeforeUnmount(stop);
</script>
<template>
  <div ref="container" class="geo-screen spider-page">
    <header>
      <div class="brand"><span class="logo">◎</span><div><small>ZH U ZH U XIA / NETWORK OBSERVATORY</small><h1>全球采集 · 地理大屏</h1></div></div>
      <div class="toolbar"><span class="live" :class="{ offline: error }">{{ error ? '连接异常' : loading ? '同步中' : '每分钟同步' }}</span><Button @click="settings = true">起点设置</Button><Button @click="fullscreen">全屏</Button></div>
    </header>
    <section class="topline"><div><span class="eyebrow">OUTBOUND REQUESTS</span><h2>从 {{ origin.name }}，连接世界</h2><p>真实出站 IP · 地理分布 · 请求轨迹</p></div><Segmented v-model:value="minutes" :options="options" @change="load" /></section>
    <div v-if="error" class="notice warning">数据加载失败，{{ data ? '当前保留上次成功结果' : '暂无可用数据' }}。<button @click="load">重新加载</button></div>
    <div class="metrics">
      <div><span>窗口内请求</span><strong>{{ data ? data.total.toLocaleString() : '—' }}</strong><small>包含重定向请求</small></div>
      <div><span>已定位请求</span><strong>{{ data ? data.mapped.toLocaleString() : '—' }}</strong><small>{{ data?.points.length ?? '—' }} 个目标 IP</small></div>
      <div><span>未定位请求</span><strong>{{ data ? data.unmapped.toLocaleString() : '—' }}</strong><small>内网 / 未知 / 展示范围外</small></div>
      <div><span>失败请求</span><strong class="failure">{{ data ? data.failed.toLocaleString() : '—' }}</strong><small>连接失败及 HTTP ≥ 400</small></div>
    </div>
    <main>
      <section class="planet">
        <div class="planet-label"><span class="eyebrow">LIVE EARTH</span><span>拖动旋转 · 滚轮缩放</span></div>
        <Globe :origin="origin" :points="data?.points ?? []" />
        <div class="origin-label"><i></i><div><b>{{ origin.name }} · 请求起点</b><span>{{ origin.latitude.toFixed(6) }}°, {{ origin.longitude.toFixed(6) }}°</span></div></div>
        <div class="legend"><span class="gold">● 起点与飞行粒子</span><span>● 目标 IP 位置</span><span>仅绘制前150条轨迹</span></div>
      </section>
      <aside>
        <div class="ranking-title"><h3>目标分布</h3><span>TOP 07 / 请求数</span></div>
        <div v-if="!destinations.length" class="empty"><span>⌁</span><h3>{{ !data ? '等待数据' : !data.total ? '此时间段暂无请求' : '暂无可定位的目标' }}</h3><p>新的采集请求将在这里留下轨迹</p></div>
        <div v-for="(point, index) in destinations" :key="point.ip" class="destination">
          <div class="destination-top"><span class="rank">0{{ index + 1 }}</span><div><b>{{ point.name }}</b><small>{{ point.ip }}</small></div><strong>{{ point.count.toLocaleString() }}</strong></div>
          <div class="bar"><i :style="{ width: `${point.count / (destinations[0]?.count || 1) * 100}%` }"></i></div>
        </div>
        <div class="ranking-foot">IP 地理位置为近似值，不代表服务器精确物理位置。</div>
      </aside>
    </main>
    <footer><span>{{ data?.coverage ?? 'HTTP 引擎出站请求；历史请求不回填' }}</span><span>{{ data ? `统计窗口 ${data.minutes} 分钟 · 更新于 ${new Date(data.to).toLocaleString()}` : '等待首次同步' }}</span></footer>
    <div v-if="data && !data.geoip_ready" class="notice">尚未配置本地 GeoIP City 数据库。请求仍正常统计；管理员设置 SPIDER_GEOIP_DB 后即可显示可定位轨迹。</div>
    <div v-if="data?.truncated" class="notice">目标超过1000个，位置查询仅展示请求最多的前1000个 IP；总请求数仍为完整统计。</div>
    <Modal v-model:open="settings" title="地理大屏 · 用户起点设置" :footer="null" destroy-on-close><OriginSettings @saved="settings = false; load()" /></Modal>
  </div>
</template>
<style scoped>
.geo-screen { padding: 28px 32px 20px; min-height: calc(100vh - 120px); background: #f9fcfd; color: #173e4c; overflow: auto; }
.geo-screen:fullscreen { height: 100vh; }
header, .topline, .toolbar, .destination-top, footer, .ranking-title { display: flex; align-items: center; justify-content: space-between; gap: 16px; }
header { padding-bottom: 22px; border-bottom: 1px solid #e2edf0; }
.brand { display: flex; align-items: center; gap: 12px; }.brand small { font-size: 9px; letter-spacing: 2px; color: #8ba5ad; }
.brand h1 { font-size: 19px; font-weight: 600; letter-spacing: 2px; }.logo { font-size: 38px; color: #0caaa4; }
.live { font-size: 12px; color: #55948e; }.live::before { content: ''; display: inline-block; width: 6px; height: 6px; margin-right: 8px; border-radius: 50%; background: #39b9a1; box-shadow: 0 0 0 4px #e6f5f2; }.offline { color: #ba6e3c; }
.topline { padding: 28px 0; }.eyebrow { font-size: 10px; letter-spacing: 3px; color: #3fa8a4; }.topline h2 { font-size: 27px; font-weight: 500; margin: 6px 0; }.topline p { color: #8ba2ab; font-size: 12px; letter-spacing: 2px; }
.metrics { display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; }.metrics > div { padding: 20px 24px; border: 1px solid #e4eef0; background: #fff; border-radius: 12px; display: flex; flex-direction: column; }.metrics span { color: #7b939d; font-size: 12px; }.metrics strong { font-size: 32px; font-weight: 500; color: #079f9c; font-variant-numeric: tabular-nums; margin: 4px 0; }.metrics small { color: #a1b0b6; font-size: 10px; }.metrics .failure { color: #cd9661; }
main { display: grid; grid-template-columns: minmax(0, 1.8fr) minmax(280px, 1fr); gap: 28px; margin-top: 20px; }.planet { position: relative; height: clamp(440px, 52vh, 720px); isolation: isolate; background: radial-gradient(ellipse at center, #dff4f3 0, #f4fafa 45%, transparent 70%); }.planet-label { position: absolute; top: 12px; left: 12px; display: flex; flex-direction: column; gap: 6px; font-size: 10px; color: #9db0b7; pointer-events: none; }.orbit { position: absolute; top: 50%; left: 50%; border: 1px solid #daebed; border-radius: 50%; transform: translate(-50%, -50%); z-index: -1; pointer-events: none; width: 67%; aspect-ratio: 1; }.orbit-two { width: 77%; border-style: dashed; opacity: .4; }.origin-label { position: absolute; left: 20px; bottom: 42px; display: flex; align-items: center; gap: 10px; pointer-events: none; }.origin-label i { width: 8px; height: 8px; border-radius: 50%; background: #efb05b; box-shadow: 0 0 0 5px #f9efdf; }.origin-label div { display: flex; flex-direction: column; gap: 5px; }.origin-label b { font-weight: 500; font-size: 12px; }.origin-label span { font-size: 10px; color: #8ba5ae; }.legend { display: flex; gap: 18px; position: absolute; bottom: 7px; left: 20px; font-size: 10px; color: #31a8a4; pointer-events: none; }.legend .gold { color: #d5a259; }
aside { background: #f1f6f8; border: 1px solid #eaf0f2; padding: 24px; border-radius: 12px; }.ranking-title h3 { font-size: 16px; font-weight: 500; }.ranking-title span { font-size: 10px; color: #96a9b1; letter-spacing: 1px; }.destination { margin-top: 20px; }.destination-top { gap: 12px; }.rank { font-size: 11px; color: #a2b6bd; }.destination-top div { flex: 1; display: flex; flex-direction: column; gap: 2px; }.destination b { font-size: 12px; font-weight: 500; }.destination small { color: #8ea5af; font-size: 10px; }.destination strong { font-size: 14px; font-weight: 500; }.bar { height: 3px; background: #e0e9ed; margin-top: 9px; border-radius: 3px; }.bar i { display: block; height: 100%; background: linear-gradient(90deg, #66c8cb, #20b2a9); border-radius: 3px; transition: width .5s; }.ranking-foot { margin-top: 24px; color: #94a9b1; font-size: 10px; }.empty { text-align: center; padding: 80px 8px; color: #89a4ad; }.empty > span { font-size: 60px; color: #9bd9d7; }.empty h3 { font-size: 15px; margin: 12px 0; }.empty p { font-size: 11px; }
footer { color: #95a9b1; font-size: 10px; border-top: 1px solid #e5eef0; padding-top: 16px; margin-top: 16px; }.notice { background: #eef5f5; padding: 12px 16px; margin-top: 12px; color: #74929b; font-size: 12px; border-radius: 6px; }.warning { color: #b67d43; background: #fff5e8; }.notice button { text-decoration: underline; }
/* 与平台共享同一套语义色，包含全屏和运行时明暗主题切换。 */
.geo-screen { background: var(--sp-bg-gradient); color: var(--sp-text); }
header, footer { border-color: var(--sp-border); }
.brand small, .topline p, .planet-label, .origin-label span, .ranking-title span,
.destination small, .ranking-foot, .rank, .metrics small, footer { color: var(--sp-muted-2); }
.logo, .eyebrow, .metrics strong, .legend { color: var(--sp-accent); }
.live { color: var(--sp-status-success); }
.live::before { background: var(--sp-status-success); box-shadow: 0 0 0 4px color-mix(in srgb, var(--sp-status-success) 12%, transparent); }
.offline, .metrics .failure { color: var(--sp-status-error); }
.metrics > div { background: var(--sp-surface); border-color: var(--sp-border); box-shadow: var(--sp-shadow); }
.metrics span { color: var(--sp-muted); }
.planet { border: 1px solid var(--sp-border); border-radius: 12px; background: radial-gradient(ellipse at center, var(--sp-accent-soft), transparent 70%), var(--sp-surface-2); }
.orbit { border-color: var(--sp-border-strong); }
.origin-label i { background: var(--sp-status-pending); box-shadow: 0 0 0 5px color-mix(in srgb, var(--sp-status-pending) 12%, transparent); }
.legend .gold { color: var(--sp-status-pending); }
aside { background: var(--sp-surface); border-color: var(--sp-border); box-shadow: var(--sp-shadow); }
.bar { background: var(--sp-surface-3); }
.bar i { background: linear-gradient(90deg, var(--sp-accent), var(--sp-accent-2)); }
.empty { color: var(--sp-muted); }.empty > span { color: var(--sp-accent-2); }
.notice { background: var(--sp-surface-3); color: var(--sp-text-2); }
.warning { color: var(--sp-status-pending); background: color-mix(in srgb, var(--sp-status-pending) 10%, var(--sp-surface)); }
@media (min-width: 1800px) { .geo-screen { padding: 36px 64px; } }
@media (max-width: 1000px) { .topline, header { flex-wrap: wrap; } main { grid-template-columns: 1fr; }.metrics { grid-template-columns: repeat(2, 1fr); }.planet { height: 500px; } }
@media (max-width: 600px) { .geo-screen { padding: 16px; }.topline h2 { font-size: 22px; }.toolbar { flex-wrap: wrap; }.planet { height: 400px; }.metrics > div { padding: 14px; }.metrics strong { font-size: 26px; }.legend { gap: 8px; font-size: 9px; }footer { flex-wrap: wrap; } }
</style>
