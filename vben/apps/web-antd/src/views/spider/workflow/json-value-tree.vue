<script setup lang="ts">
import { computed, ref, watch } from 'vue';

import { appendJsonPath, pathContains } from './json-path';

defineOptions({ name: 'JsonValueTree' });
const props = withDefaults(defineProps<{
  value: unknown;
  path: string;
  label: string;
  selected: string[];
  depth?: number;
}>(), { depth: 0 });
const emit = defineEmits<{ toggle: [path: string] }>();
const expanded = ref(props.depth < 2);
const childLimit = ref(40);
const objectKeys = computed(() => props.value && typeof props.value === 'object' && !Array.isArray(props.value) ? Object.keys(props.value) : []);
const childCount = computed(() => Array.isArray(props.value) ? props.value.length : objectKeys.value.length);
const entries = computed(() => {
  if (!expanded.value || !props.value || typeof props.value !== 'object') return [];
  const keys = Array.isArray(props.value) ? props.value.slice(0, childLimit.value).map((_, index) => String(index)) : objectKeys.value.slice(0, childLimit.value);
  return keys.map((key) => ({ key, value: (props.value as Record<string, unknown>)[key], path: appendJsonPath(props.path, Array.isArray(props.value) ? Number(key) : key) }));
});
const container = computed(() => props.value !== null && typeof props.value === 'object');
const checked = computed(() => props.selected.includes(props.path));
const partial = computed(() => !checked.value && props.selected.some((path) => pathContains(props.path, path)));
const kind = computed(() => props.value === null ? 'null' : Array.isArray(props.value) ? 'array' : typeof props.value);
const summary = computed(() => Array.isArray(props.value) ? `${props.value.length} 项` : container.value ? `${childCount.value} 个字段` : props.value === null ? 'null' : JSON.stringify(props.value));
const recordHint = computed(() => {
  if (!props.value || typeof props.value !== 'object' || Array.isArray(props.value)) return '';
  const object = props.value as Record<string, unknown>;
  return object.id !== undefined ? `id: ${String(object.id)}` : '';
});
watch(() => props.path, () => { expanded.value = props.depth < 2; childLimit.value = 40; });
</script>

<template>
  <div class="json-tree-node" role="treeitem" :aria-expanded="container ? expanded : undefined" :aria-selected="checked" :data-json-path="path">
    <div class="json-tree-row" :class="{ checked, partial }">
      <button v-if="container" class="tree-expander" :aria-label="`${expanded ? '折叠' : '展开'} ${path}`" @click="expanded = !expanded">{{ expanded ? '▾' : '▸' }}</button><span v-else class="tree-expander leaf-spacer"></span>
      <input type="checkbox" :checked="checked" :indeterminate="partial" :aria-checked="partial ? 'mixed' : checked" :aria-label="`提取 ${path}`" @change="emit('toggle', path)" />
      <button class="tree-content" :title="`${path}\n${summary}`" @click="container ? expanded = !expanded : emit('toggle', path)"><span class="tree-key">{{ label }}</span><span class="tree-kind">{{ kind }}</span><span class="tree-value">{{ summary }}</span><small v-if="recordHint" class="tree-id">{{ recordHint }}</small></button>
    </div>
    <div v-if="container && expanded" class="tree-children" role="group">
      <JsonValueTree v-for="entry in entries" :key="entry.path" :value="entry.value" :path="entry.path" :label="Array.isArray(value) ? `[${entry.key}]` : entry.key" :selected="selected" :depth="depth + 1" @toggle="emit('toggle', $event)" />
      <button v-if="childCount > childLimit" class="tree-more" :aria-label="`继续展开 ${path}`" @click="childLimit += 40">展开更多 {{ Math.min(40, childCount - childLimit) }} 项 · 已显示 {{ childLimit }}/{{ childCount }}</button>
      <span v-if="!childCount" class="tree-empty">{{ kind === 'array' ? '空列表' : '空对象' }}</span>
    </div>
  </div>
</template>

<style scoped>
.json-tree-node { min-width: 0; }
.json-tree-row { display: flex; align-items: center; gap: 4px; min-height: 29px; border-radius: 4px; padding-right: 5px; }
.json-tree-row:hover { background: var(--sp-accent-soft); }
.json-tree-row.checked { background: var(--sp-accent-soft); outline: 1px solid var(--sp-border); }
button { font: inherit; cursor: pointer; border: 0; background: transparent; color: var(--sp-muted); }
.tree-expander { display: inline-flex; flex-shrink: 0; justify-content: center; align-items: center; width: 17px; padding: 2px 0; color: var(--sp-muted); font-size: 12px; }
.leaf-spacer { height: 14px; }
input { width: 12px; height: 12px; flex-shrink: 0; margin: 0 3px 0 0; accent-color: var(--sp-accent); cursor: pointer; }
.tree-content { display: flex; align-items: center; gap: 6px; flex: 1; min-width: 0; text-align: left; padding: 4px 0; white-space: nowrap; font-size: 10px; }
.tree-key { color: var(--sp-text-2); font: 10px ui-monospace, monospace; }
.tree-kind { border-radius: 3px; padding: 1px 3px; font-size: 8px; color: var(--sp-scene-cyan); background: var(--sp-accent-soft); }
.tree-value { max-width: 190px; overflow: hidden; text-overflow: ellipsis; color: var(--sp-muted); font: 9px ui-monospace, monospace; }
.tree-id { color: var(--sp-status-success); font: 9px ui-monospace, monospace; }
.tree-children { padding-left: 13px; margin-left: 8px; border-left: 1px solid var(--sp-border); }
.tree-more { margin: 6px 0 8px; font-size: 9px; color: var(--sp-accent); }
.tree-empty { display: block; padding: 5px 20px; font-size: 9px; color: var(--sp-muted-2); }
</style>
