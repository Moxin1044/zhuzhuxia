import type { ShapeField } from './data-shape';
import type { JsonPathToken } from './json-path';

import { jsonAt, jsonRows } from './data-shape';
import { appendJsonPath, jsonPath, jsonPathTokens, pathContains } from './json-path';

export interface RecordFilter { path?: string; values?: unknown[]; indexes?: number[] }
export interface ExtractionRule { id: string; path: string; fields?: ShapeField[]; filter?: RecordFilter }

export function recordMatches(value: unknown, index: number, filter?: RecordFilter): boolean {
  if (!filter) return true;
  if (filter.indexes) return filter.indexes.includes(index);
  if (!filter.path || !filter.values) return false;
  const actual = jsonAt(value, filter.path);
  return filter.values.some((candidate) => candidate === actual);
}

/** Prefer a unique, typed business ID so reordering a response does not change the user's selection. */
export function makeRecordFilter(rows: unknown[], indexes: number[]): RecordFilter {
  for (const key of ['id', '_id', 'uuid', 'key', 'code']) {
    const values = rows.map((row) => row && typeof row === 'object' && !Array.isArray(row) ? (row as Record<string, unknown>)[key] : undefined);
    if (values.every((value) => typeof value === 'string' || typeof value === 'number') && new Set(values.map((value) => `${typeof value}:${value}`)).size === rows.length) {
      return { path: key, values: indexes.map((index) => values[index]) };
    }
  }
  return { indexes };
}

export function toggleTreePath(paths: string[], path: string, mode: 'single' | 'multiple') {
  if (paths.includes(path)) return paths.filter((selected) => selected !== path);
  if (mode === 'single') return [path];
  return [...paths.filter((selected) => !pathContains(selected, path) && !pathContains(path, selected)), path];
}

function hash(text: string) {
  let value = 2166136261;
  for (const character of text) value = Math.imul(value ^ character.charCodeAt(0), 16777619);
  return (value >>> 0).toString(16);
}

export function treeExtractionRules(source: unknown, paths: string[]): ExtractionRule[] {
  const groups = new Map<string, { path: string; filter?: RecordFilter; fields?: ShapeField[] }>();
  for (const path of paths) {
    const tokens = jsonPathTokens(path);
    const value = jsonAt(source, path);
    if (Array.isArray(value) || !tokens.length) {
      groups.set(path, { path });
      continue;
    }
    let current: unknown = source;
    let rowContext: { base: JsonPathToken[]; index: number; rows: unknown[] } | undefined;
    for (let index = 0; index < tokens.length; index += 1) {
      const token = tokens[index];
      if (Array.isArray(current) && typeof token === 'number') rowContext = { base: tokens.slice(0, index), index: token, rows: current };
      if (token === null || token === undefined || current === null || typeof current !== 'object') break;
      current = (current as Record<string, unknown>)[token];
    }
    if (rowContext) {
      const base = jsonPath(rowContext.base);
      const filter = makeRecordFilter(rowContext.rows, [rowContext.index]);
      const key = `${base}:${JSON.stringify(filter)}`;
      const relative = tokens.slice(rowContext.base.length + 1);
      const group = groups.get(key) ?? { path: base, filter, fields: [] };
      if (!relative.length) delete group.fields;
      else if (group.fields) {
        const fieldPath = jsonPath(relative, '');
        group.fields.push({ name: fieldPath, path: fieldPath });
      }
      groups.set(key, group);
    } else if (value !== null && typeof value === 'object') {
      groups.set(path, { path });
    } else {
      const base = jsonPath(tokens.slice(0, -1));
      const relative = jsonPath(tokens.slice(-1), '');
      const group = groups.get(base) ?? { path: base, fields: [] };
      group.fields?.push({ name: relative, path: relative });
      groups.set(base, group);
    }
  }
  // Combine identical field selections from different rows into one ID-filtered list rule.
  const merged = new Map<string, { path: string; filter?: RecordFilter; fields?: ShapeField[] }>();
  for (const group of groups.values()) {
    const signature = `${group.path}:${JSON.stringify(group.fields?.slice().sort((a, b) => a.path.localeCompare(b.path)))}:${group.filter?.path ?? (group.filter?.indexes ? 'indexes' : '')}`;
    const previous = merged.get(signature);
    if (previous?.filter && group.filter) {
      if (previous.filter.values && group.filter.values) previous.filter.values.push(...group.filter.values);
      else if (previous.filter.indexes && group.filter.indexes) previous.filter.indexes.push(...group.filter.indexes);
    } else merged.set(signature, group);
  }
  return [...merged.values()].map((group) => ({ id: `pick_${hash(JSON.stringify(group))}`, ...group }));
}

export function restoreTreePaths(source: unknown, rules: ExtractionRule[]): string[] {
  const paths: string[] = [];
  for (const rule of rules.filter((item) => item.id.startsWith('pick_'))) {
    if (rule.filter) {
      const rows = jsonRows(source, rule.path);
      rows.forEach((row, index) => {
        if (!recordMatches(row.value, index, rule.filter)) return;
        const base = appendJsonPath(rule.path, index);
        if (!rule.fields?.length) paths.push(base);
        else rule.fields.forEach((field) => paths.push(jsonPath(jsonPathTokens(field.path), base)));
      });
    } else if (rule.fields?.length) {
      const value = jsonAt(source, rule.path);
      if (Array.isArray(value)) value.forEach((_, index) => rule.fields?.forEach((field) => paths.push(jsonPath(jsonPathTokens(field.path), appendJsonPath(rule.path, index)))));
      else rule.fields.forEach((field) => paths.push(jsonPath(jsonPathTokens(field.path), rule.path)));
    } else paths.push(rule.path);
  }
  return paths;
}
