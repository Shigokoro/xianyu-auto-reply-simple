# -*- coding: utf-8 -*-
"""P5 取证（第四版，干净版）：路由"在用 / 可删"的双证据判定。

为什么这样写（本会话三次踩坑的教训）：
  * 所有"计数/匹配"只在本脚本内用 Python 完成；PowerShell 侧只搬运文件，不做任何计数。
  * 必须带阳性对照 + 阴性对照，且把数值打印出来；对照不达标 -> valid=false，不产出可删清单。

证据维度：
  A 运行日志精确命中：/app/logs/xianyu_*.log(.zip) 里 "API请求: <METHOD> <path>"，
     其中 {param} 匹配 [^/?\s]+  —— 这是"真的被调用过"的最强证据
  B 运行日志前缀命中：静态前缀出现在任一被记录过的请求路径里（保守，容忍动态拼接）
  C 前端引用：静态前缀出现在 /app/static/**/*.{html,js,css}
  D 文档引用：静态前缀出现在 README.md / docs/{usage,deployment,faq,configuration}.md / SECURITY.md
  E 用例引用：静态前缀出现在 /app/tests/*.py（有回归用例 = 在用）

判定（宁少勿错）：
  candidates = A==0 and B==0 and C==0 and D==0 and E==0
  review     = A==0 and B==0 and C==0 and (D>0 or E>0)

退出码：0=正常产出；2=硬断言失败（对照/规模不达标，报告标 valid=false）
"""
import glob
import json
import os
import re
import sys
import zipfile

APP = os.environ.get("APP_ROOT", "/app")
BASE_JSON = os.path.join(APP, "docs", "contract", "api-contract-baseline.json")
LOG_DIR = os.path.join(APP, "logs")
EXTRA_LOG_DIR = os.path.join(APP, "_p5")
STATIC_DIR = os.path.join(APP, "static")
TESTS_DIR = os.path.join(APP, "tests")
OUT_JSON = os.environ.get("P5_OUT", "/app/static/uploads/_vis/p5_report.json")

API_RE = re.compile(r"API请求:\s*([A-Z]+)\s+(\S+)")
PARAM_RE = re.compile(r"^\{.+\}$")
TS_RE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})")

# 阳性对照：这些是"已知在用"的路由（前一次会话的 WebUI 冒烟实测 200 / 健康检查每 30s 一次）
POSITIVE_LOG = [
    "GET /health",
    "POST /login",
    "GET /items",
    "GET /cookies",
    "GET /notification-channels",
    "GET /api/message-filters",
    "GET /api/blacklist/personal",
    "GET /api/chat/accounts",
    "GET /api/orders",
]
# 前端匹配器的阳性对照（前端里确定写死了这些字符串）
POSITIVE_FE = ["/api/chat/accounts", "/api/message-filters", "/system-settings"]
# 前端匹配器的阴性对照（不可能存在的串；命中即说明匹配器坏了）
NEGATIVE_FE = "/zzz-nonexistent-route-9f3a/"
MIN_LOG_BYTES = 1_000_000
MIN_API_LINES = 500

DOC_FILES = []
for rel in ("README.md", "SECURITY.md", "docs/usage.md", "docs/deployment.md",
            "docs/faq.md", "docs/configuration.md", "docs/release.md"):
    p = os.path.join(APP, rel)
    if os.path.exists(p):
        DOC_FILES.append(p)


def read_text_file(path):
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()
    except Exception:
        try:
            with open(path, "rb") as f:
                return f.read().decode("utf-8", "ignore")
        except Exception:
            return ""


def collect_log_text():
    """把 /app/logs 下所有 xianyu_*.log(.zip) + /app/_p5/*.log 读成一个大字符串。"""
    pats = [os.path.join(LOG_DIR, "xianyu_*.log"), os.path.join(LOG_DIR, "xianyu_*.log.zip"),
            os.path.join(EXTRA_LOG_DIR, "*.log")]
    files = []
    for pat in pats:
        files.extend(sorted(glob.glob(pat)))
    chunks = []
    meta = []
    for p in files:
        size = os.path.getsize(p)
        text = ""
        if p.endswith(".zip"):
            try:
                with zipfile.ZipFile(p) as z:
                    for n in z.namelist():
                        text += z.read(n).decode("utf-8", "ignore")
            except Exception as e:  # noqa: BLE001
                meta.append({"file": p, "bytes": size, "error": str(e)[:120]})
                continue
        else:
            text = read_text_file(p)
        lines = text.count("\n") + 1
        chunks.append(text)
        ts = TS_RE.findall(text[:4000])
        ts2 = TS_RE.findall(text[-4000:])
        meta.append({"file": os.path.basename(p), "bytes": size, "lines": lines,
                     "first_ts": ts[0] if ts else None, "last_ts": ts2[-1] if ts2 else None})
    return "\n".join(chunks), meta


def frontend_text():
    exts = (".html", ".js", ".css")
    buf = []
    n = 0
    for root, dirs, names in os.walk(STATIC_DIR):
        for nm in names:
            if nm.lower().endswith(exts):
                buf.append(read_text_file(os.path.join(root, nm)))
                n += 1
    return "\n".join(buf), n


def docs_text():
    return "\n".join(read_text_file(p) for p in DOC_FILES), [os.path.relpath(p, APP) for p in DOC_FILES]


def tests_text():
    buf = []
    for p in glob.glob(os.path.join(TESTS_DIR, "*.py")):
        buf.append(read_text_file(p))
    return "\n".join(buf)


def route_regex(method, path):
    segs = path.split("/")
    out = []
    for s in segs:
        if PARAM_RE.match(s):
            out.append(r"[^/?\s]+")
        else:
            out.append(re.escape(s))
    body = "/".join(out)
    return re.compile(r"^" + method + r"\s+" + body + r"/?(?:\?|$)")


def prefix_of(path):
    segs = path.split("/")
    last = segs[-1] if segs else ""
    if PARAM_RE.match(last):
        return "/".join(segs[:-1]) + "/"
    return path


def main():
    report = {"valid": False, "errors": [], "notes": []}

    if not os.path.exists(BASE_JSON):
        report["errors"].append("baseline json missing: " + BASE_JSON)
        emit(report)
        return 2
    baseline = json.loads(read_text_file(BASE_JSON))
    keys = sorted(baseline.keys())
    report["baseline_count"] = len(keys)
    if len(keys) < 100:
        report["errors"].append("baseline too small: %d" % len(keys))
        emit(report)
        return 2

    log_text, log_meta = collect_log_text()
    total_bytes = sum(m.get("bytes", 0) for m in log_meta)
    report["log_files"] = log_meta
    report["log_total_bytes"] = total_bytes
    report["log_total_lines"] = log_text.count("\n") + 1

    api_pairs = API_RE.findall(log_text)
    report["log_api_lines"] = len(api_pairs)
    pairs = [m + " " + p for m, p in api_pairs]
    report["log_api_window"] = {"first": log_meta[0].get("first_ts") if log_meta else None,
                                "last": log_meta[-1].get("last_ts") if log_meta else None}

    fe_text, fe_files = frontend_text()
    doc_text, doc_names = docs_text()
    t_text = tests_text()
    report["frontend_files"] = fe_files
    report["frontend_chars"] = len(fe_text)
    report["doc_files"] = doc_names
    report["tests_chars"] = len(t_text)

    # ---------- 规模断言 ----------
    if total_bytes < MIN_LOG_BYTES:
        report["errors"].append("log total bytes too small: %d" % total_bytes)
    if len(api_pairs) < MIN_API_LINES:
        report["errors"].append("api lines too few: %d" % len(api_pairs))

    # ---------- 阴性对照（匹配器不能"什么都命中"） ----------
    report["negative_control_fe"] = {"needle": NEGATIVE_FE, "hits": fe_text.count(NEGATIVE_FE)}
    if report["negative_control_fe"]["hits"] != 0:
        report["errors"].append("negative control FE matched -> matcher broken")

    # ---------- 阳性对照：日志 ----------
    ctrl = []
    for key in POSITIVE_LOG:
        if key not in baseline:
            ctrl.append({"route": key, "exact": None, "note": "not in baseline"})
            continue
        method, path = key.split(" ", 1)
        rx = route_regex(method, path)
        exact = sum(1 for s in pairs if rx.match(s))
        raw = log_text.count(path)
        ctrl.append({"route": key, "exact": exact, "raw_path_occurrences": raw})
    report["positive_controls_log"] = ctrl
    bad_ctrl = [c for c in ctrl if c.get("exact") is None or c["exact"] <= 0]
    if bad_ctrl:
        report["errors"].append("positive log controls failed: " + ", ".join(c["route"] for c in bad_ctrl))

    # ---------- 阳性对照：前端 ----------
    fe_ctrl = [{"needle": n, "hits": fe_text.count(n)} for n in POSITIVE_FE]
    report["positive_controls_fe"] = fe_ctrl
    if any(c["hits"] <= 0 for c in fe_ctrl):
        report["errors"].append("positive FE controls failed")

    if report["errors"]:
        emit(report)
        return 2

    # ---------- 逐路由判定 ----------
    rows = []
    for key in keys:
        method, path = key.split(" ", 1)
        rx = route_regex(method, path)
        exact = sum(1 for s in pairs if rx.match(s))
        other_method = sum(1 for s in pairs if s.split(" ", 1)[1].split("?")[0].rstrip("/") == path.rstrip("/"))
        pref = prefix_of(path)
        b_hits = sum(1 for s in pairs if pref and pref in s.split(" ", 1)[1])
        c_hits = fe_text.count(pref) if pref else 0
        d_hits = doc_text.count(pref) if pref else 0
        e_hits = t_text.count(pref) if pref else 0
        rows.append({
            "route": key, "prefix": pref, "prefix_len": len(pref),
            "A_exact_log": exact, "A_any_method_log": other_method,
            "B_prefix_in_log_paths": b_hits, "C_frontend": c_hits,
            "D_docs": d_hits, "E_tests": e_hits,
        })

    report["routes"] = rows
    candidates = [r for r in rows if r["A_exact_log"] == 0 and r["B_prefix_in_log_paths"] == 0
                  and r["C_frontend"] == 0 and r["D_docs"] == 0 and r["E_tests"] == 0]
    review = [r for r in rows if r["A_exact_log"] == 0 and r["B_prefix_in_log_paths"] == 0
              and r["C_frontend"] == 0 and (r["D_docs"] > 0 or r["E_tests"] > 0)]
    zero_log = [r for r in rows if r["A_exact_log"] == 0]
    report["candidates"] = candidates
    report["review"] = review
    report["zero_exact_log_count"] = len(zero_log)
    report["zero_log_routes"] = [{"route": r["route"], "C_frontend": r["C_frontend"],
                                  "D_docs": r["D_docs"], "E_tests": r["E_tests"]} for r in zero_log]
    report["valid"] = True
    emit(report)
    return 0


def emit(report):
    os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    summary = {
        "valid": report.get("valid"),
        "errors": report.get("errors"),
        "baseline": report.get("baseline_count"),
        "log_files": len(report.get("log_files", [])),
        "log_bytes": report.get("log_total_bytes"),
        "log_lines": report.get("log_total_lines"),
        "api_lines": report.get("log_api_lines"),
        "pos_ctrl": [[c.get("route"), c.get("exact")] for c in report.get("positive_controls_log", [])],
        "candidates": [c["route"] for c in report.get("candidates", [])],
        "review": [c["route"] for c in report.get("review", [])],
        "zero_exact_log": report.get("zero_exact_log_count"),
    }
    print("P5REPORT " + json.dumps(summary, ensure_ascii=False))
    print("OUT=" + OUT_JSON)


if __name__ == "__main__":
    sys.exit(main())
