# -*- coding: utf-8 -*-
"""L4 远端清理（Python 侧）：移除不受信任的第三方介入。

覆盖：
  1) XianyuAutoAsync.py           两类远端发卡（api / yifan_api）全链路 + 出网 IP 探测默认关闭
  2) config.py                    删 YIFAN_API 默认配置（作者中转服务器）
  3) global_config.yml            删 YIFAN_API 段 + ITEM_DETAIL.auto_fetch.api_url 死配置
  4) kernel/slider_stealth.py     出网 IP 探测默认关闭
  5) utils/notification_dispatcher.py  删 QQ 通知渠道实现（硬编码第三方服务器）
  6) db_manager.py                删 update_order_yifan_status

设计：每个文件先在内存改完 → 跑残留断言（必要时 py_compile）→ 全通过才写盘（临时文件 + os.replace）。
任一断言失败即整份放弃并打印 FAIL，绝不写半成品。
"""
import io
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAILED = []


def read(p):
    with io.open(p, "r", encoding="utf-8", newline="") as f:
        return f.read()


def write(p, s):
    tmp = p + ".l4tmp"
    with io.open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(s)
    os.replace(tmp, p)


def check(path, text, bads, label):
    for b in bads:
        if b in text:
            lines = text.split("\n")
            where = [str(i + 1) for i, ln in enumerate(lines) if b in ln][:5]
            det = "; ".join("L%s: %s" % (w, lines[int(w) - 1].strip()[:90]) for w in where)
            FAILED.append("%s: 残留 %r @ %s" % (label, b, det))
    return not FAILED


def cut_span(text, start, end, label):
    i = text.find(start)
    if i < 0:
        FAILED.append("%s: 找不到起点 %r" % (label, start[:70]))
        return text
    j = text.find(end, i + len(start))
    if j < 0:
        FAILED.append("%s: 找不到终点 %r" % (label, end[:70]))
        return text
    return text[:i] + text[j:]


def rep(text, old, new, label, expect=1):
    n = text.count(old)
    if n != expect:
        FAILED.append("%s: 期望 %d 处，实际 %d 处 %r" % (label, expect, n, old[:70]))
        return text
    return text.replace(old, new)


IPIFY = "'https://api.ipify.org?format=json',"
IPIFY_NEW = "''  # 默认关闭出网 IP 探测（不受信任的第三方；需要时显式设置 XY_OUTBOUND_IP_PROBE_URL），"

# ---------------------------------------------------------------- 1. XianyuAutoAsync.py
p = os.path.join(ROOT, "XianyuAutoAsync.py")
t = read(p)
n0 = len(t)
t = t.replace("APP_CONFIG, API_ENDPOINTS, YIFAN_API, RISK_CONTROL",
              "APP_CONFIG, API_ENDPOINTS, RISK_CONTROL")
t = re.sub(r"[ \t]*self\.yifan_account_waiting = \{\}.*\n", "", t)
t = re.sub(r"[ \t]*self\.yifan_account_lock = asyncio\.Lock\(\).*\n", "", t)
t = rep(t, IPIFY, IPIFY_NEW, "XianyuAutoAsync 出网IP探测默认关闭")
# 发货分发：删 api / yifan_api 两个分支，把 text 分支扶正为 if
t = re.sub(r"[ \t]*if rule\['card_type'\] == 'api':.*?\n([ \t]*)elif rule\['card_type'\] == 'text':",
           r"\1if rule['card_type'] == 'text':", t, count=1, flags=re.S)
# 删 5 个远端发卡方法（相邻，用相邻定义做边界）
t = cut_span(t, "    async def _get_api_card_content(", "    async def _get_yifan_api_card_content(",
             "XianyuAutoAsync._get_api_card_content")
t = cut_span(t, "    async def _get_yifan_api_card_content(", "    async def _call_yifan_api_with_account(",
             "XianyuAutoAsync._get_yifan_api_card_content")
t = cut_span(t, "    async def _call_yifan_api_with_account(", "    async def _ask_for_recharge_account(",
             "XianyuAutoAsync._call_yifan_api_with_account")
t = cut_span(t, "    async def _ask_for_recharge_account(", "    async def _replace_api_dynamic_params(",
             "XianyuAutoAsync._ask_for_recharge_account")
t = cut_span(t, "    async def _replace_api_dynamic_params(", "    def _recursive_replace_params(",
             "XianyuAutoAsync._replace_api_dynamic_params")
# _recursive_replace_params 到下一个方法定义
i = t.find("    def _recursive_replace_params(")
if i < 0:
    FAILED.append("XianyuAutoAsync._recursive_replace_params: 找不到")
else:
    m = re.search(r"\n(?=    (?:async )?def |class )", t[i + 10:])
    if not m:
        FAILED.append("XianyuAutoAsync._recursive_replace_params: 找不到结束边界")
    else:
        t = t[:i] + t[i + 10 + m.start():]
# handle_message 里「等待亦凡账号输入」状态机（起点→取消发货告警之后的 16 空格 try:）
m = re.search(r"[ \t]*# 【优先处理】检查是否正在等待亦凡卡劵账号输入\n", t)
if not m:
    FAILED.append("handle_message 状态机: 找不到起点")
else:
    s = m.start()
    anchor = t.find("账号确认失败次数过多，已取消发货，请重新下单。", s)
    if anchor < 0:
        FAILED.append("handle_message 状态机: 找不到尾部锚点")
    else:
        j = t.find("\n                try:\n", anchor)
        if j < 0:
            FAILED.append("handle_message 状态机: 找不到收尾 try:（16 空格）")
        else:
            t = t[:s] + t[j + 1:]
# 第二个 QQ 通知实现（硬编码 36.111.68.231）
t = cut_span(t, "    async def _send_qq_notification(", "    async def _send_dingtalk_notification(",
             "XianyuAutoAsync._send_qq_notification")
check(p, t, ["yifan", "YIFAN_API", "_get_api_card_content", "_replace_api_dynamic_params",
             "_recursive_replace_params", "78shuk", "36.111.68.231", "ipify"], "XianyuAutoAsync.py")
if os.path.exists(p + ".l4tmp"):
    os.remove(p + ".l4tmp")

# ---------------------------------------------------------------- 2. config.py
p2 = os.path.join(ROOT, "config.py")
t2 = read(p2)
t2 = re.sub(r"YIFAN_API = config\.get\('YIFAN_API', \{[^}]*\}\)\n", "", t2)
check(p2, t2, ["YIFAN_API", "116.196"], "config.py")

# ---------------------------------------------------------------- 3. global_config.yml
p3 = os.path.join(ROOT, "global_config.yml")
t3 = read(p3)
t3 = re.sub(r"\nYIFAN_API:\n(?:[ \t]+.*\n)+", "\n", t3)
t3 = re.sub(r"[ \t]*api_url: https://selfapi\.zhinianboke\.com/api/getItemDetail.*\n", "", t3)
check(p3, t3, ["YIFAN_API", "116.196", "zhinianboke"], "global_config.yml")

# ---------------------------------------------------------------- 4. kernel/slider_stealth.py
p4 = os.path.join(ROOT, "kernel", "slider_stealth.py")
t4 = read(p4)
t4 = rep(t4, IPIFY, IPIFY_NEW, "slider_stealth 出网IP探测默认关闭")

# ---------------------------------------------------------------- 5. notification_dispatcher.py
p5 = os.path.join(ROOT, "utils", "notification_dispatcher.py")
t5 = read(p5)
t5 = cut_span(t5, "async def _send_qq_notification(", "async def _send_dingtalk_notification(",
              "dispatcher._send_qq_notification")
t5 = rep(t5, "    if normalized_type == 'qq':\n"
             "        return await _send_qq_notification(config_data, message, account_id=account_id)\n", "",
         "dispatcher qq 分支")
t5 = rep(t5, "        'qq': 'qq',\n", "", "dispatcher qq 别名")
check(p5, t5, ["_send_qq_notification", "'qq'"], "notification_dispatcher.py")

# ---------------------------------------------------------------- 6. db_manager.py
p6 = os.path.join(ROOT, "db_manager.py")
t6 = read(p6)
i = t6.find("    def update_order_yifan_status(")
if i < 0:
    FAILED.append("db_manager.update_order_yifan_status: 找不到")
else:
    m = re.search(r"\n(?=    (?:async )?def )", t6[i + 10:])
    if not m:
        FAILED.append("db_manager.update_order_yifan_status: 找不到结束边界")
    else:
        t6 = t6[:i] + t6[i + 10 + m.start() + 1:]
check(p6, t6, ["update_order_yifan_status", "yifan_orderno"], "db_manager.py")

# ---------------------------------------------------------------- 写盘 + 编译校验
if FAILED:
    print("=== FAIL（未写盘）===")
    for f in FAILED:
        print("  -", f)
    sys.exit(1)

import py_compile  # noqa: E402

for path, text in ((p, t), (p2, t2), (p3, t3), (p4, t4), (p5, t5), (p6, t6)):
    if os.path.exists(path + ".l4tmp"):
        os.remove(path + ".l4tmp")
    write(path, text)
    print("WROTE %-46s %d -> %d bytes" % (os.path.basename(path), len(read(path)), len(text)))

print("=== 编译校验 ===")
for path in (p, p2, p4, p5, p6):
    py_compile.compile(path, doraise=True)
    print("  py_compile OK:", os.path.basename(path))
print("=== 残留扫描（应为 0）===")
for path in (p, p2, p3, p4, p5, p6):
    txt = read(path)
    hits = sum(txt.count(k) for k in ("116.196", "yifan", "ipify", "78shuk", "36.111.68.231", "zhinianboke", "_send_qq_notification"))
    print("  %-42s 残留=%d" % (os.path.basename(path), hits))
