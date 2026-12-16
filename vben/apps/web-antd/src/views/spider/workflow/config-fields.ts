import type { NodeFieldSchema } from './constants';

export type JsonType = 'array' | 'boolean' | 'null' | 'number' | 'object' | 'string';

export function valueType(value: unknown): JsonType {
  if (value === null) return 'null';
  if (Array.isArray(value)) return 'array';
  return typeof value as JsonType;
}

export function emptyValue(type: JsonType): unknown {
  return { array: [], boolean: false, null: null, number: 0, object: {}, string: '' }[type];
}

export function isConfigObject(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

/** Only explicit schema defaults belong in a newly created node. */
export function initialConfig(schema: Record<string, NodeFieldSchema> = {}) {
  return Object.fromEntries(
    Object.entries(schema)
      .filter(([, field]) => field.default !== undefined)
      .map(([key, field]) => [key, JSON.parse(JSON.stringify(field.default))]),
  );
}

/** Existing extension keys are preserved; JSON editing cannot invent unsupported top-level options. */
export function parseConfig(text: string, allowedKeys: Iterable<string>): Record<string, unknown> {
  const value: unknown = JSON.parse(text);
  if (!isConfigObject(value)) throw new Error('节点配置必须是 JSON 对象，不能是数组、文本或 null');
  const allowed = new Set(allowedKeys);
  const extra = Object.keys(value).filter((key) => !allowed.has(key));
  if (extra.length) throw new Error(`该节点不支持这些配置字段：${extra.join('、')}`);
  return value;
}
