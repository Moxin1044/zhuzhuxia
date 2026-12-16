<script setup lang="ts">
import type { NodeFieldSchema } from './constants';
import type { JsonType } from './config-fields';

import { computed, ref } from 'vue';

import { emptyValue, valueType } from './config-fields';

defineOptions({ name: 'ConfigValueEditor' });
const props = defineProps<{
  modelValue: unknown;
  schema?: NodeFieldSchema;
  path: string;
}>();
const emit = defineEmits<{
  'update:modelValue': [value: unknown];
}>();
const kind = computed(() => valueType(props.modelValue));
const multiline = computed(() => String(props.modelValue).includes('\n') || /(?:^|\.)(script|body|message|content|text)$/.test(props.path));
const entries = computed(() => Object.entries((props.modelValue ?? {}) as Record<string, unknown>));
const newKey = ref('');
const newType = ref<JsonType>('string');
const adding = ref(false);
const types: { value: JsonType; label: string }[] = [
  { value: 'string', label: '文本' }, { value: 'number', label: '数字' },
  { value: 'boolean', label: '布尔' }, { value: 'object', label: '对象' },
  { value: 'array', label: '数组' }, { value: 'null', label: '空值' },
];

function updateChild(key: string, value: unknown) {
  if (Array.isArray(props.modelValue)) {
    const next = [...props.modelValue];
    next[Number(key)] = value;
    emit('update:modelValue', next);
  } else {
    emit('update:modelValue', { ...(props.modelValue as object), [key]: value });
  }
}

function removeChild(key: string) {
  if (Array.isArray(props.modelValue)) {
    emit('update:modelValue', props.modelValue.filter((_, index) => index !== Number(key)));
  } else {
    emit('update:modelValue', Object.fromEntries(entries.value.filter(([name]) => name !== key)));
  }
}

const keyError = computed(() => {
  if (!newKey.value.trim()) return '请输入字段名';
  if (Object.hasOwn(props.modelValue as object, newKey.value.trim())) return '字段已存在';
  if (['__proto__', 'constructor', 'prototype'].includes(newKey.value.trim())) return '请使用其他字段名';
  return '';
});

function addChild() {
  if (kind.value === 'array') {
    emit('update:modelValue', [...(props.modelValue as unknown[]), emptyValue(newType.value)]);
  } else {
    if (keyError.value) return;
    updateChild(newKey.value.trim(), emptyValue(newType.value));
  }
  adding.value = false;
  newKey.value = '';
}

function updateNumber(event: Event) {
  const input = event.target as HTMLInputElement;
  if (input.value !== '' && Number.isFinite(input.valueAsNumber)) {
    emit('update:modelValue', input.valueAsNumber);
  } else {
    input.value = String(props.modelValue);
  }
}
</script>

<template>
  <div class="value-editor" :data-path="path">
    <select v-if="schema?.enum && kind === 'string'" :value="modelValue as string" :aria-label="path" @change="emit('update:modelValue', ($event.target as HTMLSelectElement).value)">
      <option v-if="!schema.enum.includes(modelValue as string)" :value="modelValue as string">{{ modelValue }}</option>
      <option v-for="option in schema.enum" :key="option" :value="option">{{ option }}</option>
    </select>
    <label v-else-if="kind === 'boolean'" class="boolean-control">
      <input type="checkbox" role="switch" :checked="modelValue as boolean" :aria-label="path" @change="emit('update:modelValue', ($event.target as HTMLInputElement).checked)" />
      <span>{{ modelValue ? '已启用' : '未启用' }}</span><code>{{ modelValue }}</code>
    </label>
    <input v-else-if="kind === 'number'" type="number" step="any" :value="modelValue as number" :aria-label="path" @change="updateNumber" />
    <textarea v-else-if="kind === 'string' && multiline" :value="modelValue as string" :aria-label="path" :placeholder="schema?.placeholder ?? '输入内容'" :rows="4" spellcheck="false" @input="emit('update:modelValue', ($event.target as HTMLTextAreaElement).value)" />
    <input v-else-if="kind === 'string'" type="text" :value="modelValue as string" :aria-label="path" :placeholder="schema?.placeholder ?? '输入内容'" spellcheck="false" @input="emit('update:modelValue', ($event.target as HTMLInputElement).value)" />
    <div v-else-if="kind === 'null'" class="null-value">
      <code>null</code><select aria-label="转换空值类型" value="null" @change="emit('update:modelValue', emptyValue(($event.target as HTMLSelectElement).value as JsonType))"><option v-for="type in types" :key="type.value" :value="type.value">{{ type.label }}</option></select>
    </div>
    <div v-else class="collection">
      <div class="collection-heading"><code>{{ kind === 'array' ? '[ ]' : '{ }' }}</code><span>{{ entries.length }} {{ kind === 'array' ? '项' : '个字段' }}</span></div>
      <div v-for="[key, value] in entries" :key="key" class="collection-item">
        <div class="item-heading"><code>{{ kind === 'array' ? `#${Number(key) + 1}` : key }}</code><button type="button" class="remove" :aria-label="`删除 ${path}.${key}`" @click="removeChild(key)">×</button></div>
        <ConfigValueEditor :model-value="value" :path="`${path}.${key}`" @update:model-value="updateChild(key, $event)" />
      </div>
      <div v-if="adding" class="add-row">
        <input v-if="kind === 'object'" v-model="newKey" aria-label="新增属性名" placeholder="属性名" @keydown.enter.prevent="addChild" />
        <select v-model="newType" aria-label="新增值类型"><option v-for="type in types" :key="type.value" :value="type.value">{{ type.label }}</option></select>
        <button type="button" :disabled="kind === 'object' && !!keyError" @click="addChild">添加</button>
        <button type="button" aria-label="取消添加" @click="adding = false">×</button>
        <small v-if="kind === 'object' && newKey && keyError">{{ keyError }}</small>
      </div>
      <button v-else type="button" class="add-property" @click="adding = true">＋ {{ kind === 'array' ? '添加一项' : '添加属性' }}</button>
    </div>
  </div>
</template>

<style scoped>
.value-editor { min-width: 0; }
input:not([type='checkbox']), textarea, select { box-sizing: border-box; width: 100%; padding: 9px 10px; color: var(--sp-text); background: var(--sp-surface); border: 1px solid var(--sp-border); border-radius: 7px; outline: none; font: inherit; font-size: 12px; transition: border-color .15s, box-shadow .15s; }
textarea { display: block; min-height: 38px; resize: vertical; line-height: 1.65; font-family: ui-monospace, SFMono-Regular, Consolas, monospace; }
input:focus, textarea:focus, select:focus { border-color: var(--sp-accent); box-shadow: 0 0 0 3px var(--sp-accent-soft); }
button { cursor: pointer; font: inherit; font-size: 11px; color: var(--sp-text-2); background: var(--sp-surface); border: 1px solid var(--sp-border); border-radius: 5px; padding: 4px 7px; }
button:disabled { opacity: .45; cursor: default; }
code { font-size: 11px; overflow-wrap: anywhere; }
.boolean-control { display: flex; align-items: center; gap: 9px; min-height: 36px; font-size: 12px; color: var(--sp-text-2); cursor: pointer; }
.boolean-control input { position: relative; appearance: none; width: 29px; height: 16px; margin: 0; border-radius: 10px; background: var(--sp-muted-2); cursor: pointer; transition: background .15s; }
.boolean-control input::before { content: ''; position: absolute; left: 2px; top: 2px; width: 12px; height: 12px; border-radius: 50%; background: var(--sp-surface); transition: transform .15s; }
.boolean-control input:checked { background: var(--sp-accent); }
.boolean-control input:checked::before { transform: translateX(13px); }
.boolean-control code { margin-left: auto; color: var(--sp-muted); }
.collection { padding: 9px; background: var(--sp-surface-2); border: 1px solid var(--sp-border); border-radius: 8px; }
.collection-heading, .item-heading { display: flex; align-items: center; justify-content: space-between; gap: 8px; color: var(--sp-muted); font-size: 10px; }
.collection-heading { padding-bottom: 6px; }
.collection-heading code { color: var(--sp-accent); }
.collection-item { padding: 7px 0; border-top: 1px solid var(--sp-border); }
.item-heading { margin-bottom: 5px; color: var(--sp-text-2); }
.remove { border: 0; background: transparent; padding: 0 4px; font-size: 16px; color: var(--sp-muted); }
.remove:hover { color: var(--sp-status-error); }
.add-property { width: 100%; margin-top: 5px; border-style: dashed; background: transparent; color: var(--sp-accent); }
.add-row { display: flex; gap: 5px; flex-wrap: wrap; padding-top: 8px; }
.add-row input { flex: 1; min-width: 80px; }
.add-row select { width: 70px; }
.add-row small { width: 100%; color: var(--sp-status-error); }
.null-value { display: flex; gap: 12px; align-items: center; color: var(--sp-muted); }
.null-value select { width: auto; }
</style>
