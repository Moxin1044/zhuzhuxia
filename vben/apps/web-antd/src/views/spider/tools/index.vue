<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';

import { Button, Card, Col, Empty, Input, Row, Skeleton, Spin, Tag, message } from 'ant-design-vue';

import { projectApi } from '#/api/spider';

defineOptions({ name: 'ToolList' });

const router = useRouter();
const tools = ref<any[]>([]);
const loading = ref(false);
const keyword = ref('');

const ICON_RULES: Array<{ icon: string; test: RegExp }> = [
  { icon: '🎬', test: /视频|hls|ffmpeg|mp4/i },
  { icon: '⬇️', test: /下载|download|媒体|media/i },
  { icon: '🌐', test: /翻译|translate|中文/i },
  { icon: '🔎', test: /搜索|search|关键字|关键词/i },
  { icon: '💬', test: /论坛|帖子|bbs|讨论/i },
  { icon: '🖼️', test: /图片|ocr|识别|截图/i },
  { icon: '🛡️', test: /漏洞|cve|nvd|情报|监控|安全/i },
  { icon: '🕸️', test: /抓取|采集|爬|网页/i },
];

function toolSummary(t: any) {
  return t?.config?.tool?.summary || t?.description || '点击进入查看说明并运行';
}

function toolIcon(t: any) {
  const text = `${t?.name || ''} ${toolSummary(t)}`;
  return ICON_RULES.find((item) => item.test.test(text))?.icon || '🧰';
}

function shortId(id?: string) {
  return id ? String(id).slice(0, 8) : '-';
}

const filteredTools = computed(() => {
  const kw = keyword.value.trim().toLowerCase();
  if (!kw) return tools.value;
  return tools.value.filter((t) =>
    `${t.name || ''} ${toolSummary(t)}`.toLowerCase().includes(kw),
  );
});

const sensitiveCount = computed(
  () => tools.value.filter((t) => Boolean((t.config || {}).sensitive)).length,
);

async function load() {
  loading.value = true;
  try {
    const list: any = await projectApi.list();
    const arr = Array.isArray(list) ? list : list?.items || [];
    tools.value = arr.filter((p: any) => (p.config || {}).kind === 'tool');
  } catch (error: any) {
    message.error(error?.message ?? '加载工具失败');
  } finally {
    loading.value = false;
  }
}

function openTool(t: any) {
  router.push(`/tools/${t.id}`);
}

onMounted(load);
</script>

<template>
  <div class="tools-page spider-page">
    <div class="hero">
      <div class="hero-left">
        <div class="brand">
          <span class="brand-mark">🧰</span>
          <div>
            <h1>工具</h1>
            <p>输入内容 → 点击运行，一站式完成下载、抓取、转换</p>
          </div>
        </div>
        <div class="chips">
          <span class="chip">共 {{ tools.length }} 个工具</span>
          <span v-if="keyword.trim()" class="chip live">筛出 {{ filteredTools.length }} 个</span>
          <span v-if="sensitiveCount" class="chip warn">{{ sensitiveCount }} 个仅管理员</span>
        </div>
      </div>
      <div class="hero-right">
        <Input
          v-model:value="keyword"
          class="search"
          allow-clear
          placeholder="按名称 / 说明搜索工具"
        />
        <Button :loading="loading" @click="load">刷新</Button>
      </div>
    </div>

    <div v-if="loading && !tools.length" class="tool-grid">
      <div v-for="i in 6" :key="i" class="skeleton-card">
        <Skeleton active :paragraph="{ rows: 2 }" :title="{ width: '55%' }" />
      </div>
    </div>

    <Spin v-else :spinning="loading">
      <div v-if="!filteredTools.length" class="empty-panel">
        <Empty
          :description="
            keyword.trim()
              ? '没有匹配的工具，换个关键词试试'
              : '还没有可用的工具，等待管理员在项目里配置工具型任务'
          "
        >
          <Button v-if="keyword.trim()" @click="keyword = ''">清空搜索</Button>
        </Empty>
      </div>

      <Row v-else :gutter="[16, 16]">
        <Col
          v-for="t in filteredTools"
          :key="t.id"
          :xs="24"
          :sm="12"
          :xl="8"
          :xxl="6"
        >
          <Card class="tool-card" :bordered="false" @click="openTool(t)">
            <div class="card-top">
              <span class="tool-icon">{{ toolIcon(t) }}</span>
              <div class="title-wrap">
                <span class="tool-name" :title="t.name">{{ t.name }}</span>
                <span class="tool-id" :title="t.id">#{{ shortId(t.id) }}</span>
              </div>
              <Tag v-if="(t.config || {}).sensitive" color="red">仅管理员</Tag>
            </div>

            <p class="tool-desc">{{ toolSummary(t) }}</p>

            <div class="card-tags">
              <span class="meta-chip">🧩 一键运行</span>
              <span v-if="t.engine" class="meta-chip">{{ t.engine }}</span>
            </div>

            <div class="card-foot">
              <span class="foot-hint">进入后查看输入说明与运行日志</span>
              <Button type="primary" size="small" @click.stop="openTool(t)">
                打开工具 →
              </Button>
            </div>
          </Card>
        </Col>
      </Row>
    </Spin>
  </div>
</template>

<style scoped>
.tools-page {
  padding: 12px 12px 28px;
}

.hero {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  align-items: center;
  justify-content: space-between;
  padding: 22px 26px;
  margin-bottom: 18px;
  background: var(--sp-hero-bg);
  border: 1px solid var(--sp-hero-border);
  border-radius: 20px;
  box-shadow: var(--sp-shadow);
}

.brand {
  display: flex;
  gap: 14px;
  align-items: center;
}

.brand-mark {
  display: grid;
  width: 54px;
  height: 54px;
  font-size: 26px;
  place-items: center;
  background: var(--sp-accent-soft);
  border: 1px solid var(--sp-chip-border);
  border-radius: 16px;
  box-shadow: var(--sp-shadow);
}

.hero h1 {
  margin: 0;
  font-size: 24px;
  font-weight: 700;
  letter-spacing: 0.04em;
  color: var(--sp-text);
}

.hero p {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--sp-muted);
}

.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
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

.chip.live {
  color: var(--sp-status-success);
  border-color: var(--sp-status-success);
}

.chip.warn {
  color: var(--sp-status-pending);
  border-color: var(--sp-status-pending);
}

.hero-right {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
}

.search {
  width: 220px;
  background: var(--sp-chip-bg);
  border-radius: 10px;
}

.tool-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 16px;
}

.skeleton-card {
  padding: 18px;
  background: var(--sp-surface);
  border: 1px solid var(--sp-border);
  border-radius: 16px;
}

.empty-panel {
  padding: 64px 0;
  background: var(--sp-surface);
  border: 1px dashed var(--sp-border-strong);
  border-radius: 16px;
}

.tool-card {
  height: 100%;
  overflow: hidden;
  cursor: pointer;
  background: var(--sp-surface);
  border: 1px solid var(--sp-border);
  border-radius: 16px;
  box-shadow: var(--sp-shadow);
  transition:
    transform 0.18s ease,
    border-color 0.18s ease,
    box-shadow 0.18s ease;
}

.tool-card:hover {
  border-color: var(--sp-border-strong);
  box-shadow: var(--sp-shadow-strong);
  transform: translateY(-3px);
}

.card-top {
  display: flex;
  gap: 10px;
  align-items: flex-start;
}

.tool-icon {
  display: grid;
  flex: none;
  width: 42px;
  height: 42px;
  font-size: 20px;
  place-items: center;
  background: var(--sp-accent-soft);
  border: 1px solid var(--sp-chip-border);
  border-radius: 12px;
}

.title-wrap {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.tool-name {
  overflow: hidden;
  font-size: 15px;
  font-weight: 600;
  color: var(--sp-text);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.tool-id {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 11px;
  color: var(--sp-muted-2);
}

.tool-desc {
  display: -webkit-box;
  min-height: 42px;
  margin: 12px 0 10px;
  overflow: hidden;
  font-size: 13px;
  line-height: 1.6;
  color: var(--sp-muted);
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}

.card-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.meta-chip {
  display: inline-flex;
  gap: 4px;
  align-items: center;
  padding: 2px 8px;
  font-size: 11px;
  color: var(--sp-text-2);
  background: var(--sp-surface-2);
  border: 1px solid var(--sp-border);
  border-radius: 6px;
}

.card-foot {
  display: flex;
  gap: 8px;
  align-items: center;
  justify-content: space-between;
  padding-top: 12px;
  margin-top: 14px;
  border-top: 1px solid var(--sp-border);
}

.foot-hint {
  font-size: 11px;
  color: var(--sp-muted-2);
}

@media (max-width: 640px) {
  .hero {
    padding: 18px;
    border-radius: 16px;
  }

  .search {
    width: 100%;
  }

  .hero-right {
    width: 100%;
  }
}
</style>
