"""重复实现 / 死代码审计（★ 2026-10-06 新建，可重复执行）。

用法：python tools/code_audit_dupes.py
输出：① 同作用域同名重复定义 ② 函数体逐字节相同 ③ 近似重复(>=0.85)
      ④ 真死代码（无装饰器 + 全仓仅出现1次）⑤ 登录链浏览器生命周期责任图

判据（血泪教训，别删错）：
  · 同名重复**不等于**死代码 —— FastAPI 装饰器(@app.get)在定义时即注册路由，
    前一版函数名字被覆盖但**路由仍活着**，删它 = 删掉线上接口。先看 decorator_list。
  · 函数体 md5 相同 ⇒ 真重复，按"功能相同只留一份"合并。
  · 近似(>=0.85)但不同 ⇒ 提取公共部分 + 薄封装，不要直接删。
"""
import ast, os, io, re, difflib, collections, hashlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP = {"tests", "__pycache__", ".git", "node_modules", "venv", ".venv", ".dsh_backup"}
CHAIN = ["XianyuAutoAsync.py", "kernel/slider_stealth.py", "kernel/slider_orchestrator.py",
         "kernel/slider_fallback.py", "kernel/xianyu_utils.py", "api_captcha_remote.py",
         "reply_server.py", "utils/browser_identity.py"]


def collect():
    files, srcs, funcs = [], {}, []
    for dp, dns, fns in os.walk(ROOT):
        dns[:] = [d for d in dns if d not in SKIP]
        for fn in fns:
            if fn.endswith(".py"):
                files.append(os.path.join(dp, fn))
    for p in files:
        rel = os.path.relpath(p, ROOT).replace(os.sep, "/")
        try:
            s = io.open(p, encoding="utf-8").read()
            t = ast.parse(s)
        except Exception:
            continue
        srcs[rel] = s

        def walk(n, scope):
            for ch in ast.iter_child_nodes(n):
                if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    q = (scope + "." + ch.name) if scope else ch.name
                    seg = ast.get_source_segment(s, ch) or ""
                    body = ast.dump(ast.Module(body=ch.body, type_ignores=[]))
                    funcs.append(dict(rel=rel, q=q, name=ch.name, line=ch.lineno,
                                      nl=seg.count("\n") + 1, seg=seg,
                                      deco=",".join(ast.unparse(d) for d in ch.decorator_list),
                                      md5=hashlib.md5(body.encode()).hexdigest()[:8]))
                    walk(ch, q)
        walk(t, "")
    return files, srcs, funcs


def main():
    files, srcs, funcs = collect()
    print("扫描 %d 文件 / %d 函数" % (len(files), len(funcs)))

    print("\n=== 1. 同作用域同名重复定义（★ 先看装饰器再决定删不删）===")
    c = collections.Counter((f["rel"], f["q"]) for f in funcs)
    for (rel, q), n in sorted(c.items()):
        if n > 1:
            print("  %s :: %s x%d" % (rel, q, n))
            for f in [x for x in funcs if x["rel"] == rel and x["q"] == q]:
                print("      L%-6d 装饰器=%s" % (f["line"], f["deco"] or "(无)"))

    print("\n=== 2. 函数体逐字节相同（真重复 → 只留一份）===")
    by = collections.defaultdict(list)
    for f in funcs:
        if f["nl"] >= 4:
            by[f["md5"]].append(f)
    for h, lst in by.items():
        if len(lst) > 1:
            print("  [%s] %s" % (h, " | ".join("%s::%s(L%d)" % (f["rel"], f["q"], f["line"]) for f in lst)))

    print("\n=== 3. 近似重复（>=0.85，>=12 行）===")
    cand = [f for f in funcs if f["nl"] >= 12 and not f["q"].endswith("__")]
    pairs = []
    for i in range(len(cand)):
        for j in range(i + 1, len(cand)):
            a, b = cand[i], cand[j]
            if a["md5"] == b["md5"]:
                continue
            if difflib.SequenceMatcher(None, a["seg"], b["seg"]).quick_ratio() < 0.85:
                continue
            r = difflib.SequenceMatcher(None, a["seg"], b["seg"]).ratio()
            if r >= 0.85:
                pairs.append((r, a, b))
    for r, a, b in sorted(pairs, reverse=True, key=lambda x: x[0])[:60]:
        print("  %.2f  %s::%s(L%d)  <->  %s::%s(L%d)" % (r, a["rel"], a["q"], a["line"], b["rel"], b["q"], b["line"]))
    print("  合计 %d 对" % len(pairs))

    print("\n=== 4. 真死代码（无装饰器 + 全仓仅出现1次 + 函数体>1行）===")
    allsrc = "\n".join(srcs.values())
    n = 0
    for f in funcs:
        if f["name"].startswith("__") or f["rel"].startswith(("tools/", "tests/")):
            continue
        if f["deco"] or f["nl"] <= 1:
            continue
        if len(re.findall(r"\b%s\b" % re.escape(f["name"]), allsrc)) <= 1:
            n += 1
            print("      %s::%s (L%d)" % (f["rel"], f["q"], f["line"]))
    print("  合计 %d 个" % n)

    print("\n=== 5. 登录链浏览器生命周期责任图（★ 谁开谁关谁不处理滑块）===")
    print("%-32s %6s %6s %6s %6s %6s" % ("模块", "开ctx", "开page", "关page", "关ctx", "滑块分支"))
    for rel in CHAIN:
        p = os.path.join(ROOT, rel)
        if not os.path.exists(p):
            continue
        s = io.open(p, encoding="utf-8").read()
        print("%-32s %6d %6d %6d %6d %6d" % (
            rel, s.count("new_context(") + s.count("launch_persistent_context("), s.count("new_page("),
            s.count("page.close()"), s.count(".context.close()") + s.count("browser.close()"),
            sum(s.count(k) for k in ("baxia", "nc_1_", "nc-container", "captcha", "punish"))))


if __name__ == "__main__":
    main()
