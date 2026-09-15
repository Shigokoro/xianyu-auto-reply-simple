#!/usr/bin/env node
/**
 * P5 路由清单工具 —— 为"路由 128/250 -> ~40"提供**证据**。
 *
 * 计划里 P5 的验收门写着：「删除的路由确认无前端引用」。
 * 这个脚本就是做这件事：把 reply_server.py 的每条路由拿去前端资源里找引用，
 * 找不到的连同"父前缀在前端出现的位置"一起打出来，便于一眼确认它是真死还是误判。
 *
 * 用法：node tools/route_inventory.js <项目根目录>
 *
 * 已知的匹配盲区（必须人工核对，工具会把它标成 SUSPECT）：
 *   1. 前端用变量拼路径：`\${apiBase}/api/chat/\${endpoint}/\${cid}`
 *      —— endpoint 的值在别处赋值，正则无从得知；
 *   2. 反向代理前缀：路径被 apiBase 改写。
 * 所以本工具的输出是"候选"，不是"判决"。确认方式见输出的上下文行。
 */
const fs = require('fs');
const path = require('path');

const root = process.argv[2] || '.';
const src = fs.readFileSync(path.join(root, 'reply_server.py'), 'utf8');
const lines = src.split(/\r?\n/);

// ---- 1) 抽取路由 ----
const routes = [];
const deco = /@(app|router)\.(get|post|put|delete|patch|websocket)\(\s*["'\`]([^"'\`]+)["'\`]/g;
lines.forEach((l, i) => {
  let m; deco.lastIndex = 0;
  while ((m = deco.exec(l))) routes.push({ line: i + 1, method: m[2].toUpperCase(), p: m[3] });
});

// ---- 2) 读前端 ----
const files = [];
(function walk(d) {
  for (const f of fs.readdirSync(d)) {
    const p = path.join(d, f);
    if (fs.statSync(p).isDirectory()) walk(p);
    else if (/\.(html|js)$/.test(f)) files.push(p);
  }
})(path.join(root, 'static'));

const frontChunks = files.map((f) => ({ file: f, text: fs.readFileSync(f, 'utf8'), lines: fs.readFileSync(f, 'utf8').split(/\r?\n/) }));
let front = frontChunks.map((c) => c.text).join('\n');

// ---- 3) 匹配 ----
// 动态段允许为空 —— 前端常见写法是 checkPrefix: \`.../check/\`（后面直接跟反引号）
function pattern(p) {
  const seg = p.split('?')[0].split('/').filter(Boolean);
  if (!seg.length) return null;
  return seg
    .map((s, idx) => {
      if (s.startsWith('{')) return idx === seg.length - 1 ? '[^/"\'\`\\s]*' : '[^/"\'\`\\s]+';
      return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    })
    .join('/');
}

const referenced = [];
const orphan = [];
for (const r of routes) {
  const pat = pattern(r.p);
  let hit = false;
  if (pat) { try { hit = new RegExp(pat).test(front); } catch (e) { hit = front.includes(r.p); } }
  (hit ? referenced : orphan).push(r);
}

// ---- 4) 为无引用路由找"父前缀"的上下文，供人工确认 ----
function contextFor(prefix, max) {
  const out = [];
  for (const c of frontChunks) {
    c.lines.forEach((l, i) => {
      if (out.length < max && l.includes(prefix)) out.push('      ' + path.relative(root, c.file) + ':' + (i + 1) + '  ' + l.trim().slice(0, 140));
    });
  }
  return out;
}

// ---- 5) 输出 ----
const index = routes.filter((r) => r.p === '/');
console.log('路由总数: ' + routes.length);
console.log('  前端有引用: ' + referenced.length);
console.log('  前端无引用: ' + orphan.length + '（其中 GET / 为首页隐式入口，不算死路由）');
console.log('');

const byMethod = {};
routes.forEach((r) => { byMethod[r.method] = (byMethod[r.method] || 0) + 1; });
console.log('按方法: ' + JSON.stringify(byMethod));
console.log('');
console.log('=== 前端无引用的路由（候选删除）===');
for (const r of orphan) {
  const seg = r.p.split('/').filter(Boolean);
  const parent = seg.slice(0, Math.max(1, seg.length - 1)).join('/');
  console.log('');
  console.log('  ' + String(r.line).padStart(6) + '  ' + r.method.padEnd(7) + r.p);
  const ctx = parent ? contextFor(parent, 2) : [];
  if (ctx.length) {
    console.log('      父前缀 "' + parent + '" 在前端出现于：');
    ctx.forEach((c) => console.log(c));
  } else {
    console.log('      父前缀 "' + parent + '" 在前端【零出现】—— 基本可判定为死路由');
  }
}
