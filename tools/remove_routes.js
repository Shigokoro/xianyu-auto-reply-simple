#!/usr/bin/env node
/**
 * 无损删除 FastAPI 路由。
 *
 * 用法：node tools/remove_routes.js <reply_server.py> <path> [<path> ...]
 *
 * 只删"装饰器 + 它修饰的那个函数"，并做三重防护：
 *   1. 路径必须精确匹配（含引号），避免误伤前缀相同的路由；
 *   2. 删除前统计路由总数，删除后必须恰好减少 N 条；
 *   3. 删完做一次括号平衡检查（防止把 dict/list 字面量切断）。
 *
 * 任何一条不满足就整体放弃、不写盘。
 */
const fs = require('fs');

const file = process.argv[2];
const targets = process.argv.slice(3);
if (!file || !targets.length) { console.error('用法: node tools/remove_routes.js <file> <path...>'); process.exit(2); }

const orig = fs.readFileSync(file, 'utf8');
let lines = orig.split(/\r?\n/);

const ROUTE_RE = /^\s*@(app|router)\.(get|post|put|delete|patch|websocket)\(/;
const DEF_RE = /^(async )?def |^class /;

function countRoutes(arr) {
  return arr.filter((l) => ROUTE_RE.test(l)).length;
}
const before = countRoutes(lines);

const removed = [];
for (const t of targets) {
  // 1) 精确定位装饰器行：路径必须完全一致
  const needle = JSON.stringify(t);          // "\"/api/x\""
  const alt = "'" + t + "'";
  let idx = -1;
  for (let i = 0; i < lines.length; i++) {
    if (!ROUTE_RE.test(lines[i])) continue;
    const l = lines[i];
    if (l.includes(needle) || l.includes(alt)) { idx = i; break; }
  }
  if (idx < 0) { console.error('找不到路由: ' + t); process.exit(3); }

  // 2) 往上吃掉连续的装饰器行
  let start = idx;
  while (start > 0 && /^\s*@/.test(lines[start - 1])) start--;

  // 3) 往下找函数定义
  let defLine = -1;
  for (let i = idx + 1; i < lines.length; i++) {
    if (DEF_RE.test(lines[i])) { defLine = i; break; }
    if (ROUTE_RE.test(lines[i])) break;
  }
  if (defLine < 0) { console.error('路由 ' + t + ' 后面找不到函数定义'); process.exit(4); }

  // 4) 找函数结束：下一个顶层 def / class / 装饰器
  let end = lines.length;
  for (let i = defLine + 1; i < lines.length; i++) {
    if (DEF_RE.test(lines[i]) || ROUTE_RE.test(lines[i])) { end = i; break; }
  }
  // 回退掉尾部的空行
  while (end > defLine && lines[end - 1].trim() === '') end--;

  removed.push({ path: t, from: start + 1, to: end, n: end - start });
  lines.splice(start, end - start);
  // splice 之后行号失效，重新扫描即可（targets 用路径而非行号定位，天然安全）
}

const after = countRoutes(lines);
if (before - after !== targets.length) {
  console.error('路由数校验失败: 删除前 ' + before + '，删除后 ' + after + '，期望减少 ' + targets.length);
  process.exit(5);
}

const out = lines.join('\n');
// 5) 括号平衡
const bal = (s, a, b) => s.split(a).length - s.split(b).length;
for (const [a, b] of [['(', ')'], ['[', ']'], ['{', '}']]) {
  if (bal(out, a, b) !== bal(orig, a, b)) {
    console.error('括号平衡被破坏: ' + a + b);
    process.exit(6);
  }
}

fs.writeFileSync(file, out, 'utf8');
console.log('已删除 ' + targets.length + ' 条路由（' + before + ' -> ' + after + '）:');
removed.forEach((r) => console.log('  ' + r.path + '  行 ' + r.from + '-' + r.to + '（' + r.n + ' 行）'));
