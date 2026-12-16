<script setup lang="ts">
// @Moxin1044 2026-12-14
import { onMounted, ref } from 'vue';

import { Button, Card, Empty, Spin, Tag, message } from 'ant-design-vue';

import { pluginApi } from '#/api/spider';

defineOptions({ name: 'PluginManager' });

const loading = ref(false);
const saving = ref(false);
const items = ref<any[]>([]);
const current = ref('');
const code = ref('');
const dirty = ref(false);

async function load() {
  loading.value = true;
  try {
    const res: any = await pluginApi.list();
    items.value = res?.items ?? res ?? [];
  } catch (err: any) {
    message.error(err?.message || '读取插件列表失败');
  } finally {
    loading.value = false;
  }
}

async function open(name: string) {
  if (dirty.value && !window.confirm('当前文件有未保存修改，切换会丢失，确定？')) {
    return;
  }
  try {
    const res: any = await pluginApi.get(name);
    current.value = res?.name ?? name;
    code.value = res?.code ?? '';
    dirty.value = false;
  } catch (err: any) {
    message.error(err?.message || '读取文件失败');
  }
}

async function save() {
  if (!current.value) return;
  saving.value = true;
  try {
    await pluginApi.save(current.value, code.value);
    dirty.value = false;
    message.success('已保存，下次运行生效');
    await load();
  } catch (err: any) {
    message.error(err?.message || '保存失败');
  } finally {
    saving.value = false;
  }
}

function onUpload(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  input.value = '';
  if (!file) return;
  if (!file.name.endsWith('.py')) {
    message.warning('只支持 .py 文件');
    return;
  }
  pluginApi
    .upload(file)
    .then(() => {
      message.success(`已上传 ${file.name}`);
      load();
    })
    .catch((err: any) => message.error(err?.message || '上传失败'));
}

async function download(name: string) {
  try {
    const blob: any = await pluginApi.download(name);
    const data = blob instanceof Blob ? blob : new Blob([blob]);
    const url = URL.createObjectURL(data);
    const a = document.createElement('a');
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  } catch (err: any) {
    message.error(err?.message || '下载失败');
  }
}

async function remove(name: string) {
  if (!window.confirm(`删除插件 ${name}？正在使用它的任务会失败。`)) return;
  try {
    await pluginApi.remove(name);
    if (current.value === name) {
      current.value = '';
      code.value = '';
    }
    message.success('已删除');
    load();
  } catch (err: any) {
    message.error(err?.message || '删除失败');
  }
}

function fmtSize(n: number) {
  if (n > 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  if (n > 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${n} B`;
}

onMounted(load);
</script>

<template>
  <div class="plugin-page">
    <Card class="panel" :bordered="false" title="插件文件">
      <div class="toolbar">
        <Button @click="load" :loading="loading">刷新</Button>
        <label class="upload">
          <input type="file" accept=".py" hidden @change="onUpload" />
          <Button>上传 .py</Button>
        </label>
        <span class="hint">放在 {{ '{数据目录}/plugins' }}，plugin.python 节点按文件名引用</span>
      </div>

      <Spin :spinning="loading">
        <div v-if="items.length === 0" class="empty"><Empty description="还没有插件" /></div>
        <div v-for="p in items" :key="p.name" class="row" :class="{ active: p.name === current }">
          <div class="name" @click="open(p.name)">{{ p.name }}</div>
          <div class="meta">{{ fmtSize(p.size) }} · {{ p.modified_at }}</div>
          <div class="ops">
            <Button size="small" type="link" @click="open(p.name)">编辑</Button>
            <Button size="small" type="link" @click="download(p.name)">下载</Button>
            <Button size="small" type="link" danger @click="remove(p.name)">删除</Button>
          </div>
        </div>
      </Spin>
    </Card>

    <Card v-if="current" class="panel editor" :bordered="false">
      <template #title>
        <span>{{ current }}</span>
        <Tag v-if="dirty" color="orange">未保存</Tag>
      </template>
      <textarea
        v-model="code"
        class="code"
        spellcheck="false"
        @input="dirty = true"
      ></textarea>
      <div class="actions">
        <Button type="primary" :loading="saving" @click="save">保存</Button>
        <Button @click="download(current)">下载</Button>
      </div>
    </Card>
  </div>
</template>

<style scoped>
.plugin-page {
  display: grid;
  gap: 16px;
  grid-template-columns: minmax(320px, 1fr) minmax(420px, 1.4fr);
  align-items: start;
  padding: 16px;
}
.panel {
  background: var(--sp-panel, #141726);
  border-radius: 12px;
}
.toolbar {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 12px;
}
.upload { display: inline-block; }
.hint { color: #8b93a7; font-size: 12px; }
.row {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 8px;
  align-items: center;
  padding: 8px 10px;
  border-radius: 8px;
  cursor: pointer;
}
.row:hover, .row.active { background: rgba(109, 40, 217, 0.18); }
.name {
  flex: 1 1 100%;
  font-family: ui-monospace, monospace;
  font-size: 13px;
  word-break: break-all;
}
.meta { color: #8b93a7; font-size: 12px; }
.empty { padding: 40px 0; }
.editor { display: flex; flex-direction: column; gap: 8px; }
.code {
  width: 100%;
  min-height: 420px;
  max-height: 62vh;
  padding: 12px;
  color: #d6deeb;
  font-family: ui-monospace, monospace;
  font-size: 12.5px;
  line-height: 1.6;
  background: #0d1019;
  border: 1px solid #232a3d;
  border-radius: 8px;
  resize: vertical;
}
.actions { display: flex; gap: 8px; justify-content: flex-end; }
</style>
