<script setup lang="ts">
import type { ListCandidate, ShapeField } from './data-shape';
import type { ExtractionRule, RecordFilter } from './json-selection';

import { computed, ref, watch } from 'vue';

import { describeJson, jsonAt, jsonRows, shapePreview } from './data-shape';
import { appendJsonPath } from './json-path';
import { makeRecordFilter, recordMatches, restoreTreePaths, toggleTreePath, treeExtractionRules } from './json-selection';
import JsonValueTree from './json-value-tree.vue';

const props = defineProps<{
  kind: 'extract' | 'store';
  config: Record<string, any>;
  preview: unknown;
  loaded: boolean;
  loading: boolean;
  sourceError?: string;
  candidates?: ListCandidate[];
}>();
const emit = defineEmits<{ update: [value: Record<string, any>]; preview: []; error: [message: string] }>();
const templateText = ref('{}');
const templateError = ref('');
const activeListId = ref('');
const recordPage = ref(1);
const selectedRecordIndex = ref(0);
const pageSize = 10;
const selectionMode = ref<'single' | 'multiple'>('multiple');
const treeOpen = ref(true);
const listRules = computed<ExtractionRule[]>(() => props.kind === 'extract' && Array.isArray(props.config.lists) ? props.config.lists : []);
const activeRule = computed(() => listRules.value.find((rule) => rule.id === activeListId.value) ?? listRules.value[0]);
const fields = computed<ShapeField[]>(() => activeRule.value?.fields ?? (Array.isArray(props.config.fields) ? props.config.fields : []));
const fieldsDefined = computed(() => activeRule.value?.fields !== undefined || props.config.fields !== undefined);
const recordFilter = computed<RecordFilter | undefined>(() => activeRule.value?.filter ?? props.config.filter);
const treePaths = computed(() => props.loaded ? restoreTreePaths(props.preview, listRules.value) : []);
const storeMode = computed(() => props.config.format !== undefined ? 'template' : props.config.fields !== undefined ? 'fields' : 'raw');
const paths = computed(() => props.loaded ? describeJson(props.preview) : []);
const effectivePath = computed(() => activeRule.value?.path || props.config.path || props.candidates?.[0]?.path || '$');
const activeCandidate = computed(() => props.candidates?.find((candidate) => candidate.path === effectivePath.value));
const extracted = computed(() => props.kind === 'extract' ? jsonAt(props.preview, effectivePath.value) : props.preview);
const records = computed(() => !props.loaded ? [] : jsonRows(props.preview, props.kind === 'extract' ? effectivePath.value : '$'));
const recordColumns = computed(() => {
  const keys = new Set<string>();
  records.value.forEach(({ value }) => {
    if (value && typeof value === 'object' && !Array.isArray(value)) Object.keys(value).forEach((key) => keys.add(key));
    else keys.add('value');
  });
  return [...keys];
});
const recordPageCount = computed(() => Math.max(1, Math.ceil(records.value.length / pageSize)));
const pageRecords = computed(() => records.value.slice((recordPage.value - 1) * pageSize, recordPage.value * pageSize));
const pickedRecordIndexes = computed(() => records.value.flatMap((record, index) => recordFilter.value && recordMatches(record.value, index, recordFilter.value) ? [index] : []));
const extractedRecordCount = computed(() => recordFilter.value ? pickedRecordIndexes.value.length : records.value.length);
const sample = computed(() => records.value[selectedRecordIndex.value]?.value ?? (props.kind === 'extract' && activeCandidate.value ? activeCandidate.value.sample : Array.isArray(extracted.value) ? extracted.value[0] : extracted.value));
const selectedSourceKey = computed(() => records.value[selectedRecordIndex.value]?.key ?? activeCandidate.value?.keys[0]);
const fieldCandidates = computed(() => !records.value.length ? [] : sample.value && typeof sample.value === 'object' && !Array.isArray(sample.value)
  ? recordColumns.value.map((name) => ({ name, path: name }))
  : sample.value !== undefined ? [{ name: 'value', path: '$' }] : []);
const outputPreview = computed(() => {
  if (!props.loaded) return '';
  try {
    if (recordFilter.value && !recordMatches(sample.value, selectedRecordIndex.value, recordFilter.value)) return '当前记录未被勾选，不会提取或保存。';
    if (fieldsDefined.value && !fields.value.length) return '当前没有勾选字段，不会抓取任何记录。可继续勾选或恢复自动提取。';
    let output = fields.value.length ? shapePreview(sample.value, fields.value, selectedSourceKey.value) : sample.value && typeof sample.value === 'object' && !Array.isArray(sample.value) ? sample.value : { value: sample.value };
    if (props.kind === 'store' && storeMode.value === 'template') {
      const replace = (value: any): any => {
        if (typeof value === 'string') {
          const match = value.match(/^\{\{\s*record(?:\.([\p{L}\p{N}_.\[\]-]+))?\s*\}\}$/u);
          if (match) return jsonAt(sample.value, match[1] ?? '$') ?? null;
          return value.replace(/\{\{\s*record\.([\p{L}\p{N}_.\[\]-]+)\s*\}\}/gu, (_, path) => String(jsonAt(sample.value, path) ?? ''));
        }
        if (Array.isArray(value)) return value.map(replace);
        if (value && typeof value === 'object') return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, replace(item)]));
        return value;
      };
      output = replace(props.config.format);
    }
    return JSON.stringify(output, null, 2) ?? '路径没有匹配结果';
  } catch (error: any) { return error.message; }
});

function update(key: string, value: unknown) {
  const next = { ...props.config };
  if ((key === 'fields' || key === 'path' || key === 'filter') && activeRule.value) {
    next.lists = listRules.value.map((rule) => rule === activeRule.value ? { ...rule, [key]: value } : rule);
    emit('update', next);
    return;
  }
  if (value === undefined) delete next[key];
  else next[key] = value;
  emit('update', next);
}
function toggleList(candidate: ListCandidate) {
  const next = listRules.value.some((rule) => rule.path === candidate.path)
    ? listRules.value.filter((rule) => rule.path !== candidate.path)
    : [...(selectionMode.value === 'single' ? [] : listRules.value), { id: candidate.id, path: candidate.path }];
  if (next.some((rule) => rule.id === candidate.id)) activeListId.value = candidate.id;
  update('lists', next.length ? next : undefined);
}
function selectTreeNode(path: string) {
  const selected = toggleTreePath(treePaths.value, path, selectionMode.value);
  const next = { ...props.config };
  delete next.path;
  delete next.fields;
  delete next.lists;
  delete next.filter;
  if (selected.length) {
    next.lists = treeExtractionRules(props.preview, selected);
    activeListId.value = next.lists[0]?.id ?? '';
  } else next.filter = { indexes: [] };
  emit('update', next);
}
function resetSelection() {
  const next = { ...props.config };
  if (props.kind === 'extract') {
    delete next.lists;
    delete next.path;
    delete next.fields;
  }
  delete next.filter;
  activeListId.value = '';
  emit('update', next);
}
function toggleRecord(index: number) {
  const selected = pickedRecordIndexes.value;
  const next = selected.includes(index) ? selected.filter((item) => item !== index) : [...(selectionMode.value === 'single' ? [] : selected), index];
  update('filter', makeRecordFilter(records.value.map((record) => record.value), next));
  selectedRecordIndex.value = index;
}
function toggleAllRecords() {
  const selected = selectionMode.value === 'single' ? [selectedRecordIndex.value] : records.value.map((_, index) => index);
  update('filter', makeRecordFilter(records.value.map((record) => record.value), pickedRecordIndexes.value.length === selected.length ? [] : selected));
}
function toggleColumn(column: string) {
  const path = appendJsonPath('', column);
  const selected = fields.value.some((field) => field.path === path);
  const next = selected ? fields.value.filter((field) => field.path !== path) : [...(selectionMode.value === 'single' ? [] : fields.value), { name: path, path }];
  if (props.kind === 'store' && props.config.format !== undefined) {
    const config: Record<string, any> = { ...props.config, fields: next };
    delete config.format;
    emit('update', config);
  } else update('fields', next);
}
function renameList(value: string) {
  const current = activeRule.value;
  if (!current) return;
  update('lists', listRules.value.map((rule) => rule === current ? { ...rule, id: value } : rule));
  activeListId.value = value;
}
function cellValue(row: unknown, key: string) {
  const value = row && typeof row === 'object' && !Array.isArray(row) ? (row as Record<string, unknown>)[key] : row;
  return value === null ? 'null' : value === undefined ? '—' : typeof value === 'object' ? JSON.stringify(value) : String(value);
}
watch([effectivePath, () => props.preview, () => activeRule.value?.id], () => {
  const first = recordFilter.value ? records.value.findIndex((record, index) => recordMatches(record.value, index, recordFilter.value)) : 0;
  selectedRecordIndex.value = Math.max(0, first);
  recordPage.value = Math.floor(selectedRecordIndex.value / pageSize) + 1;
});
function updateField(index: number, key: keyof ShapeField, value: string) {
  const next = fields.value.map((field, i) => i === index ? { ...field, [key]: value } : field);
  if (key === 'type' && value === 'auto') delete next[index]!.type;
  update('fields', next);
}
function changeMode(value: string) {
  const next = { ...props.config };
  delete next.fields;
  delete next.format;
  if (value === 'fields') next.fields = [];
  if (value === 'template') next.format = {};
  templateError.value = '';
  emit('error', '');
  emit('update', next);
}
function updateTemplate(text: string) {
  templateText.value = text;
  try {
    const value = JSON.parse(text);
    if (!value || Array.isArray(value) || typeof value !== 'object') throw new Error('模板必须是 JSON 对象');
    templateError.value = '';
    emit('error', '');
    update('format', value);
  } catch (error: any) {
    templateError.value = error.message;
    emit('error', error.message);
  }
}
watch(() => props.config.format, (value) => {
  templateText.value = JSON.stringify(value ?? {}, null, 2);
  templateError.value = '';
  emit('error', '');
}, { immediate: true, deep: true });
</script>

<template>
  <section class="shape-editor">
    <div class="shape-heading"><strong>{{ kind === 'extract' ? 'JSON 内容与取值' : '保存记录格式' }}</strong><button :disabled="loading" @click="emit('preview')">{{ loading ? '正在读取…' : '识别上游结果' }}</button></div>
    <p class="shape-description">{{ kind === 'extract' ? '自动识别上游响应；可提取整个对象、列表或单个值。' : '定义最终入库 JSON 的字段与结构，仅写入你选择的字段。' }}</p>
    <label>数据来源 <small>留空自动沿用上游</small><input :value="typeof config.source === 'string' ? config.source : ''" placeholder="自动识别，或输入 {{input.json}}" aria-label="数据格式来源" @change="update('source', ($event.target as HTMLInputElement).value || undefined)" /></label>
    <div v-if="loaded" class="selection-toolbar"><span>选择方式</span><button :class="{ active: selectionMode === 'single' }" :aria-pressed="selectionMode === 'single'" @click="selectionMode = 'single'">单选</button><button :class="{ active: selectionMode === 'multiple' }" :aria-pressed="selectionMode === 'multiple'" @click="selectionMode = 'multiple'">多选</button><button class="reset-selection" @click="resetSelection">恢复自动提取</button></div>
    <section v-if="kind === 'extract' && loaded" class="json-selection-panel">
      <div class="tree-heading"><button :aria-expanded="treeOpen" @click="treeOpen = !treeOpen">{{ treeOpen ? '▾' : '▸' }} 完整 JSON 树</button><span>{{ treePaths.length }} 个已选节点</span></div>
      <p>逐层展开到最底层；勾选字段、值、记录或列表后自动生成规则。父子路径互斥，单选时下一次选择会替换上一项。</p>
      <div v-if="treeOpen" class="json-selection-tree" role="tree" aria-label="可勾选的完整 JSON 结果" :aria-multiselectable="selectionMode === 'multiple'"><JsonValueTree :value="preview" path="$" label="$" :selected="treePaths" @toggle="selectTreeNode" /></div>
      <div v-if="treePaths.length" class="tree-selected-paths"><code v-for="path in treePaths" :key="path">{{ path }}<button :aria-label="`取消提取 ${path}`" @click="selectTreeNode(path)">×</button></code></div>
    </section>
    <div v-if="kind === 'extract' && loaded && candidates?.length" class="list-discovery"><div class="fields-heading"><strong>自动发现 {{ candidates.length }} 个列表</strong><small>可勾选多个，分别定义字段</small></div><label v-for="candidate in candidates" :key="candidate.id" class="list-option"><input type="checkbox" :checked="listRules.some(rule => rule.path === candidate.path)" :aria-label="`选择列表 ${candidate.path}`" @change="toggleList(candidate)" /><span><code>{{ candidate.path }}</code><small>{{ candidate.count }} 条 · {{ candidate.kind === 'id-map' ? 'ID 对象集合' : '数组列表' }}{{ candidate.path.includes('*') ? ' · 动态 ID / 通配适配' : '' }}</small></span></label></div>
    <div v-if="listRules.length" class="list-rules"><label>当前编辑的列表<select :value="activeRule?.id" aria-label="当前列表规则" @change="activeListId = ($event.target as HTMLSelectElement).value"><option v-for="(rule, index) in listRules" :key="rule.id" :value="rule.id">{{ rule.id.startsWith('pick_') ? `树选择 ${index + 1}` : rule.id }} · {{ rule.path }}</option></select></label><label v-if="!activeRule?.id.startsWith('pick_')">列表标识 ID<input :value="activeRule?.id" aria-label="列表标识 ID" placeholder="例如 products / users" @input="renameList(($event.target as HTMLInputElement).value)" /></label></div>
    <label v-if="kind === 'extract'">{{ activeRule ? '当前列表路径' : '提取路径（留空自动识别列表）' }}<input :value="activeRule?.path ?? config.path ?? ''" :placeholder="`自动：${candidates?.[0]?.path ?? '$.data.items'}，支持 * 动态 ID`" aria-label="JSON 提取路径" @input="update('path', ($event.target as HTMLInputElement).value || undefined)" /></label>
    <label v-else>保存方式<select :value="storeMode" aria-label="保存方式" @change="changeMode(($event.target as HTMLSelectElement).value)"><option value="raw">原样保存 JSON 记录</option><option value="fields">自定义字段映射</option><option value="template">自定义 JSON 模板</option></select></label>
    <div v-if="sourceError" class="shape-error">{{ sourceError }}</div>
    <div v-if="loaded" class="record-browser">
      <div class="record-summary"><strong>{{ records.length }}<small>条记录</small></strong><span>{{ recordColumns.length }} 个字段{{ kind === 'extract' && candidates?.length ? ` · ${candidates.length} 个候选列表` : '' }}</span></div>
      <div class="record-selection-status">{{ recordFilter ? `仅抓取勾选的 ${extractedRecordCount} 条记录` : '尚未筛选：默认抓取全部记录；勾选后仅抓取所选记录' }}<button v-if="recordFilter" @click="update('filter', undefined)">恢复全部</button></div>
      <div class="records-table-wrap"><table class="records-table"><thead><tr><th><input type="checkbox" :checked="!!records.length && pickedRecordIndexes.length === records.length" :indeterminate="pickedRecordIndexes.length > 0 && pickedRecordIndexes.length < records.length" aria-label="选择当前列表的全部记录" @change="toggleAllRecords" />#</th><th v-for="column in recordColumns.slice(0, 8)" :key="column"><label class="column-selection"><input type="checkbox" :checked="fields.some(field => field.path === appendJsonPath('', column))" :aria-label="`提取字段 ${column}`" @change="toggleColumn(column)" />{{ column }}</label></th></tr></thead><tbody><tr v-for="(record, index) in pageRecords" :key="index" :class="{ selected: selectedRecordIndex === (recordPage - 1) * pageSize + index, picked: pickedRecordIndexes.includes((recordPage - 1) * pageSize + index) }" tabindex="0" @click="selectedRecordIndex = (recordPage - 1) * pageSize + index" @keydown.enter="selectedRecordIndex = (recordPage - 1) * pageSize + index"><td><input type="checkbox" :checked="pickedRecordIndexes.includes((recordPage - 1) * pageSize + index)" :aria-label="`抓取第 ${(recordPage - 1) * pageSize + index + 1} 条记录`" @click.stop @change="toggleRecord((recordPage - 1) * pageSize + index)" />{{ (recordPage - 1) * pageSize + index + 1 }}</td><td v-for="column in recordColumns.slice(0, 8)" :key="column" :title="cellValue(record.value, column)">{{ cellValue(record.value, column) }}</td></tr></tbody></table></div>
      <div class="record-pagination"><button :disabled="recordPage <= 1" aria-label="上一页记录" @click="recordPage--">←</button><span>第 {{ recordPage }} / {{ recordPageCount }} 页 · 每页 {{ pageSize }} 条</span><button :disabled="recordPage >= recordPageCount" aria-label="下一页记录" @click="recordPage++">→</button></div>
      <small class="record-tip">行复选框决定抓取哪些记录，表头复选框决定抓取哪些字段；点击行内容只预览{{ recordColumns.length > 8 ? '；表格展示前 8 列' : '' }}</small>
    </div>
    <details v-if="loaded" class="source-details"><summary>结构路径 {{ paths.length }} 个 · 由首条样本归纳，非记录数量</summary><div class="path-list"><button v-for="entry in paths" :key="entry.path" :title="entry.sample" @click="kind === 'extract' ? update('path', entry.path) : undefined"><code>{{ entry.path }}</code><span>{{ entry.type }}</span><small>{{ entry.sample }}</small></button></div></details>
    <div v-if="kind === 'extract' || storeMode === 'fields'" class="shape-fields">
      <div class="fields-heading"><span>{{ kind === 'extract' ? activeRule ? '当前列表独立字段' : '输出字段（不定义则保留原内容）' : '最终记录字段' }}</span><button :disabled="!fieldCandidates.length || !loaded" @click="update('fields', fieldCandidates)">按内容生成</button></div>
      <button v-if="kind === 'extract' && effectivePath.includes('*')" class="map-source-id" :disabled="fields.some(field => field.path === '$key')" @click="update('fields', [...fields, { name: 'source_id', path: '$key' }])">＋ 映射动态来源 ID（$key）</button>
      <div v-for="(field, index) in fields" :key="index" class="shape-field-row">
        <div><input :value="field.name" placeholder="字段名，如 product.title" :aria-label="`格式字段 ${index + 1} 名称`" @input="updateField(index, 'name', ($event.target as HTMLInputElement).value)" /><button :aria-label="`删除格式字段 ${index + 1}`" @click="update('fields', fields.filter((_, i) => i !== index))">×</button></div>
        <input :value="field.path" placeholder="来源路径，如 name / $ / $.price" :aria-label="`格式字段 ${index + 1} 路径`" @input="updateField(index, 'path', ($event.target as HTMLInputElement).value)" />
        <select :value="field.type ?? 'auto'" :aria-label="`格式字段 ${index + 1} 类型`" @change="updateField(index, 'type', ($event.target as HTMLSelectElement).value)"><option value="auto">保留原始类型</option><option value="string">文本 string</option><option value="number">数字 number</option><option value="integer">整数 integer</option><option value="boolean">布尔 boolean</option><option value="object">对象 object</option><option value="array">数组 array</option></select>
      </div>
      <button class="add-shape-field" @click="update('fields', [...fields, { name: '', path: '$' }])">＋ 添加格式字段</button>
    </div>
    <div v-if="kind === 'store' && storeMode === 'template'" class="shape-template"><label>最终 JSON 结构<small>使用 record 引用每条输入记录</small></label><textarea :value="templateText" :rows="8" aria-label="保存 JSON 模板" spellcheck="false" placeholder='{"title":"{{record.title}}"}' @input="updateTemplate(($event.target as HTMLTextAreaElement).value)" /><div v-if="templateError" class="shape-error">{{ templateError }}</div></div>
    <details v-if="loaded" open class="shape-preview"><summary>最终{{ kind === 'extract' ? '提取' : '保存' }}格式 · 第 {{ records.length ? selectedRecordIndex + 1 : 0 }} / {{ records.length }} 条</summary><pre>{{ outputPreview.slice(0, 8000) }}</pre></details>
  </section>
</template>

<style scoped>
.shape-editor { margin-top: 17px; padding: 13px 11px; background: var(--sp-surface-2); border: 1px solid var(--sp-scene-border); border-radius: 9px; }
.shape-heading, .fields-heading { display: flex; align-items: center; justify-content: space-between; gap: 5px; font-size: 11px; color: var(--sp-text-2); }
.shape-heading strong { font-weight: 550; }
button { color: var(--sp-accent); background: transparent; border: 0; font: inherit; font-size: 10px; cursor: pointer; }
button:disabled { opacity: .4; cursor: default; }
.shape-description { margin: 9px 0 12px; color: var(--sp-muted); font-size: 10px; line-height: 1.8; }
.selection-toolbar { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; margin-top: 12px; color: var(--sp-muted); font-size: 10px; }
.selection-toolbar > button { padding: 4px 7px; border: 1px solid var(--sp-border); border-radius: 4px; color: var(--sp-muted); }
.selection-toolbar > button.active { background: var(--sp-accent-soft); border-color: var(--sp-accent); color: var(--sp-accent); }
.selection-toolbar > .reset-selection { margin-left: auto; border: 0; padding-right: 0; color: var(--sp-accent); font-size: 9px; }
.json-selection-panel { padding: 10px 8px; margin-top: 12px; border: 1px solid var(--sp-scene-border); border-radius: 8px; background: var(--sp-surface); }
.tree-heading { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
.tree-heading > button { color: var(--sp-text-2); font-size: 11px; font-weight: 550; padding: 0; }
.tree-heading > span { color: var(--sp-scene-cyan); font-size: 9px; }
.json-selection-panel > p { margin: 8px 0; color: var(--sp-muted); font-size: 9px; line-height: 1.8; }
.json-selection-tree { max-height: 360px; overflow: auto; padding: 3px 0; scrollbar-width: thin; }
.tree-selected-paths { display: flex; flex-direction: column; gap: 5px; max-height: 120px; overflow: auto; padding-top: 8px; margin-top: 6px; border-top: 1px solid var(--sp-border); }
.tree-selected-paths code { display: flex; align-items: center; justify-content: space-between; gap: 5px; padding: 4px 6px; background: var(--sp-accent-soft); border-radius: 4px; color: var(--sp-accent); font-size: 9px; overflow-wrap: anywhere; }
.tree-selected-paths button { padding: 0 2px; font-size: 13px; }
label { display: block; margin-top: 10px; font-size: 10px; color: var(--sp-text-2); }
label small { color: var(--sp-muted); font-size: 9px; margin-left: 5px; }
input, select, textarea { display: block; box-sizing: border-box; width: 100%; min-width: 0; margin-top: 6px; padding: 8px; color: var(--sp-text); background: var(--sp-surface); border: 1px solid var(--sp-border); border-radius: 6px; font: 10px/1.5 ui-monospace, monospace; outline: none; }
input:focus, select:focus, textarea:focus { border-color: var(--sp-accent); }
textarea { resize: vertical; }
.source-details, .shape-preview { margin-top: 13px; border-top: 1px solid var(--sp-border); padding-top: 10px; }
.record-browser { margin-top: 13px; padding: 10px 0; border-top: 1px solid var(--sp-border); }
.record-summary { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; gap: 8px; }
.record-summary strong { color: var(--sp-scene-cyan); font-size: 23px; font-weight: 550; font-variant-numeric: tabular-nums; }
.record-summary strong small { color: var(--sp-text-2); margin-left: 6px; font-size: 10px; font-weight: 400; }
.record-summary > span { color: var(--sp-muted); font-size: 9px; }
.records-table-wrap { max-height: 250px; overflow: auto; border: 1px solid var(--sp-border); border-radius: 6px; }
.records-table { width: 100%; min-width: 300px; border-collapse: collapse; font-size: 9px; background: var(--sp-surface); }
.records-table th { position: sticky; top: 0; z-index: 1; background: var(--sp-surface-3); color: var(--sp-text-2); font-weight: 500; text-align: left; }
.records-table td, .records-table th { max-width: 120px; padding: 7px; border-bottom: 1px solid var(--sp-border); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.records-table td { color: var(--sp-text-2); cursor: pointer; }
.records-table input[type='checkbox'] { display: inline-block; width: 12px; height: 12px; min-width: 12px; margin: 0 5px 0 0; padding: 0; accent-color: var(--sp-accent); vertical-align: middle; cursor: pointer; }
.column-selection { display: inline-flex; align-items: center; gap: 0; margin: 0; color: var(--sp-text-2); cursor: pointer; font-size: 9px; }
.record-selection-status { display: flex; align-items: center; justify-content: space-between; gap: 6px; margin-bottom: 9px; color: var(--sp-muted); font-size: 9px; line-height: 1.7; }
.record-selection-status button { flex-shrink: 0; padding: 0; font-size: 9px; }
.records-table tr.picked td:first-child { color: var(--sp-status-success); }
.records-table tr.selected td { color: var(--sp-accent); background: var(--sp-accent-soft); }
.records-table tr:hover td { background: var(--sp-accent-soft); }
.record-pagination { display: flex; align-items: center; justify-content: space-between; margin-top: 8px; }
.record-pagination > span, .record-tip { color: var(--sp-muted); font-size: 9px; line-height: 1.7; }
.record-tip { display: block; margin-top: 6px; }
summary { color: var(--sp-muted); cursor: pointer; font-size: 10px; }
.path-list { max-height: 190px; overflow: auto; margin-top: 8px; }
.path-list button { display: grid; grid-template-columns: 1fr auto; gap: 4px; width: 100%; padding: 7px 4px; text-align: left; border-bottom: 1px solid var(--sp-border); }
.path-list code { overflow-wrap: anywhere; color: var(--sp-accent); font-size: 10px; }
.path-list span { font-size: 9px; color: var(--sp-muted); }
.path-list small { grid-column: 1 / -1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--sp-muted-2); font-size: 9px; }
.shape-fields { margin-top: 17px; }
.list-discovery { margin-top: 13px; padding: 10px 8px; background: var(--sp-surface); border: 1px solid var(--sp-border); border-radius: 7px; }
.list-discovery .fields-heading { align-items: flex-start; flex-direction: column; gap: 6px; }
.list-discovery .fields-heading small { color: var(--sp-muted); font-size: 9px; }
.list-option { display: flex; align-items: flex-start; gap: 7px; padding: 7px 0; margin: 0; border-top: 1px solid var(--sp-border); cursor: pointer; }
.list-option:first-of-type { margin-top: 8px; }
.list-option input { width: 13px; margin: 2px 0 0; accent-color: var(--sp-accent); }
.list-option span { min-width: 0; }
.list-option code { display: block; font-size: 9px; overflow-wrap: anywhere; color: var(--sp-text-2); }
.list-option small { display: block; margin: 4px 0 0; font-size: 8px; color: var(--sp-muted); }
.list-rules { padding-bottom: 7px; }
.map-source-id { padding: 7px 0; font-size: 9px; }
.fields-heading { font-size: 10px; }
.shape-field-row { padding: 8px; margin-top: 8px; background: var(--sp-surface); border: 1px solid var(--sp-border); border-radius: 7px; }
.shape-field-row > div { display: flex; align-items: center; gap: 4px; }
.shape-field-row > div input { margin-top: 0; }
.shape-field-row button { color: var(--sp-status-error); font-size: 16px; }
.add-shape-field { width: 100%; padding: 7px; margin-top: 8px; border: 1px dashed var(--sp-border); border-radius: 6px; }
.shape-preview pre { margin: 8px 0 0; padding: 10px; max-height: 240px; overflow: auto; color: var(--sp-code-text); background: var(--sp-code-bg); border-radius: 6px; font: 10px/1.8 ui-monospace, monospace; }
.shape-error { margin-top: 8px; color: var(--sp-status-error); font-size: 10px; line-height: 1.8; }
</style>
