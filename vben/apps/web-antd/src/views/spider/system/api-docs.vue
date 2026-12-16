<script setup lang="ts">
import { computed, ref } from 'vue';
import { Button, Card, message, Table } from 'ant-design-vue';
import { useAppConfig } from '@vben/hooks';
import { requestClient } from '#/api/request';

defineOptions({ name: 'ApiDocs' });
const { apiURL } = useAppConfig(import.meta.env, import.meta.env.PROD);
const apiBase = new URL(`${apiURL.replace(/\/$/, '')}/v1`, window.location.origin).href;
const docsUrl = new URL('/docs', apiBase).href;
const openapiUrl = new URL(`${apiURL.replace(/\/$/, '')}/openapi.json`, window.location.origin).href;
const operations = ref<{ id: string; method: string; path: string; summary: string }[]>([]);
const loading = ref(false);
const loaded = ref(false);
const guide = ref('');
async function loadGuide() {
  try { guide.value = (await requestClient.get<{ markdown: string }>('/v1/guide')).markdown; }
  catch { /* 请求客户端统一处理错误。 */ }
}
const skillPrompt = '请从 https://github.com/Moxin1044/zhuzhuxia 安装 Skill/zhuzhuxia-api 到当前 AI 客户端的用户 Skill 目录；使用我已有的仓库授权，不覆盖已有文件，不读取或上传我的 API Token。';
const example = computed(() => `curl '${apiBase}/projects' -H 'X-API-Token: <你的个人令牌>'`);
async function copy(text: string) {
  try { await navigator.clipboard.writeText(text); message.success('已复制'); }
  catch { message.warning('复制失败，请手动选择文本复制'); }
}
async function loadOperations() {
  loading.value = true;
  try {
    const response = await fetch(openapiUrl);
    if (!response.ok) throw new Error('OpenAPI 加载失败');
    const schema = await response.json();
    operations.value = Object.entries(schema.paths ?? {}).flatMap(([path, methods]) => {
      if (!path.startsWith('/api/v1/')) return [];
      return Object.entries(methods as Record<string, { summary?: string }>).filter(([method]) =>
        ['get', 'post', 'put', 'patch', 'delete'].includes(method)).map(([method, operation]) => ({
        id: `${method}:${path}`, method: method.toUpperCase(), path, summary: operation.summary ?? '',
      }));
    });
    loaded.value = true;
  } catch { message.error('无法读取在线接口目录，请检查 API 地址或查看静态使用指南'); }
  finally { loading.value = false; }
}
</script>

<template>
  <div class="spider-page api-docs">
    <h1>API 文档与 AI 集成</h1>
    <Card title="用户 API">
      <p>入口：<code>{{ apiBase }}</code></p>
      <p>在个人中心创建 API Token，通过 X-API-Token 请求头调用。Token 继承用户角色和项目权限，不能跨租户访问。</p>
      <p>读取权限：projects:read、runs:read、schedules:read、data:read、tools:read。对应写入使用 :write。空 scopes 或 * 为用户权限内全量访问，建议使用最小权限。</p>
      <p>创建项目、触发采集与执行工具需要 operator 及以上角色。任务总数量不限，仍保留分页、并发和安全限速。</p>
      <pre>{{ example }}</pre>
      <div class="actions"><Button @click="copy(example)">复制调用示例</Button><Button @click="loadGuide">读取完整使用指南</Button><a :href="docsUrl" target="_blank" rel="noopener noreferrer">在线交互文档</a><a :href="openapiUrl" target="_blank" rel="noopener noreferrer">OpenAPI JSON</a></div>
      <pre v-if="guide" class="guide">{{ guide }}</pre>
    </Card>
    <Card title="工具发现与链式调用">
      <p>GET /tools 获取当前工具目录；GET /tools/{type} 获取参数说明。POST /tools/{type}/execute 传入 project_id、config、input、vars，检查 ok 后将 output 传给下一次 input。</p>
      <p>新增注册工具自动出现在目录。浏览器上下文不跨单次调用保留，复杂采集应保存工作流，再 POST /projects/{id}/runs 异步执行。</p>
      <p>GET /runs、GET /tasks 查询任务，GET /schedules 查看定时任务，GET /projects/{id}/records 分页获取记录。写请求超时后先确认状态，不要重复触发。</p>
      <p>地理大屏：GET /geo/traffic?minutes=1440（data:read），支持30/60/360/720/1440分钟；GET /geo/origin（system:read）、PUT /geo/origin（system:write）读取或修改个人起点。定位需部署本地 GeoIP City 数据库，统计仅含新产生的 HTTP 引擎出站请求，不含浏览器或插件自建网络。</p>
    </Card>
    <Card title="一句话安装 AI Skill">
      <p>{{ skillPrompt }}</p>
      <div class="actions"><Button type="primary" @click="copy(skillPrompt)">复制一句话安装指令</Button><Button @click="copy('python Skill/install.py')">复制本地一行安装命令</Button></div>
      <p>本地安装先克隆仓库，再从仓库根目录执行 python Skill/install.py。默认安装到 ~/.agents/skills，可使用 --target 指定客户端目录；已有目录不会覆盖。</p>
      <p>设置 ZZX_URL 和 ZZX_API_TOKEN 环境变量后使用。不要把真实令牌发给 AI 聊天或写入 Skill。</p>
    </Card>
    <Card title="实时接口目录">
      <Button :loading="loading" @click="loadOperations">{{ loaded ? '刷新接口目录' : '读取在线接口目录' }}</Button>
      <Table v-if="loaded" :data-source="operations" row-key="id" :columns="[{ title: '方法', dataIndex: 'method', width: 100 }, { title: '路径', dataIndex: 'path' }, { title: '说明', dataIndex: 'summary' }]" :pagination="{ pageSize: 15 }" :scroll="{ x: 700 }" />
    </Card>
  </div>
</template>

<style scoped>
.api-docs { display: flex; flex-direction: column; gap: 16px; padding: 20px; }
.api-docs h1 { font-size: 22px; font-weight: 600; }
.api-docs p { margin-bottom: 12px; line-height: 1.8; }
.api-docs pre { overflow-x: auto; padding: 12px; background: var(--sp-surface-2); }
.api-docs .guide { white-space: pre-wrap; overflow-wrap: anywhere; max-height: 600px; overflow-y: auto; }
.actions { display: flex; align-items: center; gap: 16px; flex-wrap: wrap; margin: 12px 0; }
</style>
