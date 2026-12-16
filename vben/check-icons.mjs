// 校验路由/布局中引用的 iconify 图标名是否存在于对应图标集
import fs from 'node:fs';
import path from 'node:path';

const ROOT = path.resolve('apps/web-antd/src');
const ICON_SETS = {
  lucide:
    'node_modules/.pnpm/@iconify+json@2.2.520/node_modules/@iconify/json/json/lucide.json',
};

const files = [];
function walk(dir) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(p);
    else if (/\.(ts|vue)$/.test(entry.name)) files.push(p);
  }
}
walk(ROOT);

const used = new Map();
for (const file of files) {
  const text = fs.readFileSync(file, 'utf8');
  for (const m of text.matchAll(/([a-z0-9-]+):([a-z0-9-]+)/g)) {
    if (!ICON_SETS[m[1]]) continue;
    if (!used.has(`${m[1]}:${m[2]}`)) used.set(`${m[1]}:${m[2]}`, []);
    used.get(`${m[1]}:${m[2]}`).push(path.relative(ROOT, file));
  }
}

const sets = {};
for (const [prefix, file] of Object.entries(ICON_SETS)) {
  sets[prefix] = JSON.parse(fs.readFileSync(file, 'utf8'));
}

let missing = 0;
for (const [icon, where] of [...used.entries()].sort()) {
  const [prefix, name] = icon.split(':');
  const set = sets[prefix];
  const ok = Boolean(set.icons?.[name] || set.aliases?.[name]);
  if (!ok) {
    missing += 1;
    console.log(`MISSING ${icon}  (${[...new Set(where)].join(', ')})`);
  }
}
console.log(`checked ${used.size} icons, missing ${missing}`);
process.exit(missing ? 1 : 0);
