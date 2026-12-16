import assert from 'node:assert/strict';
import { emptyValue, initialConfig, parseConfig, valueType } from './apps/web-antd/src/views/spider/workflow/config-fields.ts';

const schema = {
  url: { type: 'string', title: 'URL' },
  headers: { type: 'object', title: '请求头' },
  enabled: { type: 'boolean', title: '启用', default: false },
  retries: { type: 'number', title: '重试', default: 0 },
  fields: { type: 'array', title: '字段', default: [] },
};
const config = initialConfig(schema);
assert.deepEqual(config, { enabled: false, retries: 0, fields: [] });
assert.equal(Object.hasOwn(config, 'url'), false, 'Optional fields must not be injected');
config.fields.push('changed');
assert.deepEqual(schema.fields.default, [], 'Defaults must not share mutable state');

const source = { headers: { 'X-Custom': 'value' }, fields: [{ name: 'title', selector: 'h1' }], enabled: false, retries: 0 };
assert.deepEqual(parseConfig(JSON.stringify(source), Object.keys(source)), source, 'Round trip must preserve exact keys and types');
assert.throws(() => parseConfig('{"unrelated":true}', ['url']), /不支持/);
for (const input of ['[]', 'null', '42', '"text"', '{']) {
  assert.throws(() => parseConfig(input, []), `Reject invalid config: ${input}`);
}
assert.deepEqual(parseConfig('{"extension":{"dynamic":true}}', ['extension']), { extension: { dynamic: true } });
for (const type of ['array', 'boolean', 'null', 'number', 'object', 'string']) {
  assert.equal(valueType(emptyValue(type)), type);
}
console.log('PASS: config defaults, exact-key roundtrip, unsupported-field rejection, JSON validation, nested dynamic keys and typed values');
