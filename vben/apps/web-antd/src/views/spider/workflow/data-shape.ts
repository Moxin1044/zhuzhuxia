import { jsonPathTokens } from './json-path';

export interface ShapeField {
  name: string;
  path: string;
  type?: string;
  default?: unknown;
  required?: boolean;
}

export interface ListCandidate {
  id: string;
  path: string;
  kind: 'array' | 'id-map';
  count: number;
  sample: unknown;
  keys: (string | number | null)[];
  fields: string[];
}

export function jsonAt(value: unknown, path: string): unknown {
  const tokens = jsonPathTokens(path);
  function walk(current: unknown, index: number): unknown {
    if (index === tokens.length) return current;
    const key = tokens[index];
    if (key === null && current && typeof current === 'object') return Object.values(current).map((item) => walk(item, index + 1));
    if (key === null || key === undefined) return undefined;
    if (current === null || typeof current !== 'object') return undefined;
    return walk((current as Record<string, unknown>)[key], index + 1);
  }
  return walk(value, 0);
}

export function jsonRows(value: unknown, path: string) {
  const tokens = jsonPathTokens(path);
  function matches(current: unknown, index: number, sourceKey: string | number | null): { value: unknown; key: string | number | null }[] {
    if (index === tokens.length) return [{ value: current, key: sourceKey }];
    const token = tokens[index];
    if (token === null && current && typeof current === 'object') {
      return Object.entries(current).flatMap(([key, child]) => matches(child, index + 1, Array.isArray(current) ? sourceKey ?? Number(key) : key));
    }
    if (token === null || token === undefined) return [];
    if (!current || typeof current !== 'object' || !Object.hasOwn(current, token)) return [];
    return matches((current as Record<string, unknown>)[token], index + 1, sourceKey);
  }
  return matches(value, 0, null).flatMap(({ value: found, key }) => (Array.isArray(found) ? found : [found]).map((row, index) => ({ value: row, key: key ?? index })));
}

export function describeJson(value: unknown) {
  const rows: { path: string; type: string; sample: string }[] = [];
  function visit(current: unknown, path: string, depth: number) {
    if (rows.length >= 160 || depth > 8) return;
    const type = current === null ? 'null' : Array.isArray(current) ? 'array' : typeof current;
    const sample = current === null ? 'null' : Array.isArray(current) ? `${current.length} 项` : type === 'object' ? `${Object.keys(current as object).length} 个字段` : String(current).slice(0, 90);
    rows.push({ path, type, sample });
    if (Array.isArray(current)) { if (current.length) visit(current[0], `${path}[0]`, depth + 1); }
    else if (current && typeof current === 'object') Object.entries(current).forEach(([key, child]) => visit(child, `${path}.${key}`, depth + 1));
  }
  visit(value, '$', 0);
  return rows;
}

export function shapePreview(row: unknown, fields: ShapeField[], sourceKey?: string | number | null) {
  const result: Record<string, unknown> = {};
  for (const field of fields) {
    if (!field.name.trim()) continue;
    let value = field.path === '$key' ? sourceKey : field.path === '$value' ? row : jsonAt(row, field.path || field.name);
    if (value === undefined) value = field.default ?? null;
    if (value !== null) {
      if (field.type === 'string') value = typeof value === 'object' || typeof value === 'boolean' ? JSON.stringify(value) : String(value);
      else if (field.type === 'number' || field.type === 'integer') {
        const number = Number(value);
        if (!Number.isFinite(number) || (field.type === 'integer' && !Number.isInteger(number))) throw new Error(`${field.name} 不能转换为${field.type === 'integer' ? '整数' : '数字'}`);
        value = number;
      } else if (field.type === 'boolean') {
        if (!['true', 'false', '1', '0', 'yes', 'no', '是', '否'].includes(String(value).toLowerCase())) throw new Error(`${field.name} 不能转换为布尔值`);
        value = ['true', '1', 'yes', '是'].includes(String(value).toLowerCase());
      } else if (field.type === 'object' || field.type === 'array') {
        value = typeof value === 'string' ? JSON.parse(value) : value;
        if (field.type === 'array' ? !Array.isArray(value) : value === null || Array.isArray(value) || typeof value !== 'object') throw new Error(`${field.name} 类型不匹配`);
      }
    }
    const tokens = jsonPathTokens(field.name);
    if (!tokens.length || tokens.some((key) => key === null || ['__proto__', 'constructor', 'prototype'].includes(String(key)))) throw new Error('字段名不合法');
    const keys = tokens.map(String);
    let target = result;
    for (const key of keys.slice(0, -1)) {
      if (target[key] !== undefined && (target[key] === null || typeof target[key] !== 'object')) throw new Error('字段路径冲突');
      target = (target[key] ??= {}) as Record<string, unknown>;
    }
    const last = keys.at(-1)!;
    if (Object.hasOwn(target, last)) throw new Error('字段名称重复或路径冲突');
    target[last] = value;
  }
  return result;
}
