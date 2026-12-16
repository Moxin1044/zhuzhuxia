<!-- @Moxin1044 2026-12-14 站内信收件箱 -->
<script setup lang="ts">
import type { InboxMessage } from '#/api/spider';

import { computed, onMounted, ref } from 'vue';

import { Button, Card, Empty, Segmented, Tag, message } from 'ant-design-vue';

import { inboxApi } from '#/api/spider';

defineOptions({ name: 'InboxCenter' });

const LEVEL_META: Record<string, { color: string; text: string }> = {
  error: { color: 'red', text: '错误' },
  info: { color: 'blue', text: '通知' },
  success: { color: 'green', text: '成功' },
  warning: { color: 'orange', text: '警告' },
};

const rows = ref<InboxMessage[]>([]);
const unread = ref(0);
const loading = ref(false);
const filter = ref<'all' | 'unread'>('all');

const filtered = computed(() =>
  filter.value === 'unread' ? rows.value.filter((r) => !r.read) : rows.value,
);

function unwrap(res: any) {
  if (res && typeof res === 'object' && 'config' in res && 'data' in res) return res.data;
  return res;
}

async function load() {
  loading.value = true;
  try {
    const data: any = unwrap(await inboxApi.list({ limit: 100 }));
    rows.value = data.items ?? [];
    unread.value = data.unread ?? 0;
  } finally {
    loading.value = false;
  }
}

async function markRead(row: InboxMessage) {
  if (row.read) return;
  await inboxApi.markRead(row.id);
  row.read = true;
  unread.value = Math.max(0, unread.value - 1);
}

async function openLink(row: InboxMessage) {
  await markRead(row);
  if (row.link) window.open(row.link, '_blank', 'noopener');
}

async function markAll() {
  const data: any = unwrap(await inboxApi.markAllRead());
  message.success(`已标记 ${data.marked ?? 0} 条为已读`);
  await load();
}

async function remove(row: InboxMessage) {
  await inboxApi.remove(row.id);
  await load();
}

function fmt(ts: string) {
  return ts ? ts.replace('T', ' ').slice(0, 19) : '';
}

onMounted(load);
</script>

<template>
  <div class="p-4">
    <Card :loading="loading">
      <template #title>
        <div class="flex items-center gap-3">
          <span>站内信</span>
          <Tag v-if="unread > 0" color="red">{{ unread }} 条未读</Tag>
        </div>
      </template>
      <template #extra>
        <div class="flex items-center gap-2">
          <Segmented
            v-model:value="filter"
            :options="[
              { label: '全部', value: 'all' },
              { label: '未读', value: 'unread' },
            ]"
          />
          <Button size="small" @click="load">刷新</Button>
          <Button size="small" type="primary" ghost @click="markAll">全部已读</Button>
        </div>
      </template>

      <Empty v-if="filtered.length === 0" description="还没有消息" />

      <div v-else class="flex flex-col gap-2">
        <div
          v-for="row in filtered"
          :key="row.id"
          class="rounded-lg border border-gray-200 p-3 transition hover:border-blue-400 dark:border-gray-700"
          :class="row.read ? 'opacity-70' : 'bg-blue-50/40 dark:bg-blue-900/10'"
        >
          <div class="flex items-start justify-between gap-3">
            <div class="min-w-0 flex-1">
              <div class="flex flex-wrap items-center gap-2">
                <Tag :color="LEVEL_META[row.level]?.color ?? 'blue'">
                  {{ LEVEL_META[row.level]?.text ?? row.level }}
                </Tag>
                <span class="truncate font-medium">{{ row.title }}</span>
                <Tag v-if="!row.read" color="red">未读</Tag>
              </div>
              <div v-if="row.body" class="mt-1 text-sm text-gray-500">{{ row.body }}</div>
              <div class="mt-1 text-xs text-gray-400">
                {{ fmt(row.created_at) }}
                <span v-if="row.source"> · {{ row.source }}</span>
              </div>
            </div>
            <div class="flex shrink-0 items-center gap-2">
              <Button v-if="row.link" size="small" type="link" @click="openLink(row)">
                打开
              </Button>
              <Button v-if="!row.read" size="small" @click="markRead(row)">已读</Button>
              <Button size="small" danger type="text" @click="remove(row)">删除</Button>
            </div>
          </div>
        </div>
      </div>
    </Card>
  </div>
</template>
