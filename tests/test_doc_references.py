# -*- coding: utf-8 -*-
"""文档引用守卫：活文档里指向仓库文件的引用必须真的存在。

为什么有这条守卫（本仓 §0 的原话：「订正数字没用，换成可执行的守卫才有用」）：
2026-09-17 的全仓审计抓到一大批**文档与仓库现实之间的漂移**，成因是两次搬家没回改引用 ——
  · f97a02b 把 docs/ 分成 docs/ + docs/handoff/ + docs/contract/ + docs/archive/
  · 63f6277 把仓库/容器/镜像从 xianyu-l4 / xianyu-auto-reply-fix 改名为 xianyu-auto-reply-simple
结果 docs/PLAN-C-PROGRESS.md、docs/api-delegated-keys.json、docs/P5-EVIDENCE-REPORT.md、
release_precheck.py 之类的引用全部指向不存在的路径，而**没有任何一道闸能发现**。这条就是那道闸。

范围（LIVE_DOCS）：只查「应当反映现状」的活文档。历史快照（docs/handoff/ 下那批、
docs/archive/**、BASELINE.md）**刻意不查** —— 它们记录的是当时的真实状态，不该被拿来当现状，
也不该为了通过检查而被改写（篡改历史比留着旧路径更糟）。
"""
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

BT = chr(96)  # 反引号：用 chr() 构造，免得在源码里直接写出来

# 应当反映现状的活文档（相对仓库根）
LIVE_DOCS = [
    "README.md",
    "docs/README.md",
    "docs/DESIGN-REQUIREMENTS.md",
    "docs/PROJECT-STRUCTURE.md",
    "docs/BACKLOG.md",
    "docs/恢复指引.md",
    "docs/deployment.md",
    "docs/configuration.md",
    "docs/usage.md",
    "docs/faq.md",
    "docs/release.md",
    "docs/handoff/HANDOFF-PROMPT.md",
    "docs/handoff/HANDOFF-L4-POST-P7.md",
]

# 运行时目录/挂载点：文档里出现 data/xxx.db、logs/xxx.log 这类很正常，
# 它们不在仓库里（是 bind 挂载），不该被当成"文件不存在"。
RUNTIME_PREFIXES = ("data/", "logs/", "backups/", "browser_data/", "trajectory_history/",
                    "static/uploads/", "_vis/", "uploads/")

# 只在「溯源/历史」语境出现的引用，允许它不存在（键 = 引用原文，值 = 理由）
ALLOW = {
    "xianyu-auto-reply-fix/": "上游项目/旧目录名，仅作溯源",
    "services/notification_test.py":
        "这是该文件**改名前的旧名**，文档正是在记录它被 .gitignore 静默吃掉的那次事故（现为 notification_preview.py）",
    "utils/item_publisher.py":
        "文档原话就是「已不存在」——它随 item-publish 下线（f0bbc6c）被删除，这里是有意写出来的反例",
    "tools/l4_gate.ps1":
        "改名前的旧工具名（现为 tools/gate.ps1）；HANDOFF-PROMPT 那一段正是在记录 2026-09-17 的改名清理",
    "tools/l4_push.ps1":
        "改名前的旧工具名（现为 tools/push.ps1）；同上一行，属「记录已消失的路径」而非活引用",
}

LINK_RE = re.compile(r"\]\(([^)#:]+?)(?:#[^)]*)?\)")
# 反引号里的、看起来像仓库内相对路径的 token：含 "/" 且以常见扩展名结尾
PATH_RE = re.compile(BT + r"([A-Za-z0-9_./\u4e00-\u9fff-]+)" + BT)
PATH_EXT = (".py", ".md", ".json", ".yml", ".yaml", ".sh", ".bat", ".ps1", ".js",
            ".css", ".html", ".txt", ".db", ".log", ".ini", ".cfg", ".toml")


def read_text(path):
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def looks_like_repo_path(tok):
    if "/" not in tok:
        return False
    if tok.startswith(("/", "http", "~")) or "\\" in tok or ":" in tok:
        return False
    if any(ch in tok for ch in "*?<>{}$ "):
        return False
    if not tok.lower().endswith(PATH_EXT):
        return False
    if any(tok.startswith(p) for p in RUNTIME_PREFIXES):
        return False
    # 首段必须是仓库里真实存在的目录：否则像「启用/退出恢复模式.bat」
    # 「usage/deployment/faq/configuration/release.md」这种用斜杠并列文档名的写法会被误判成路径。
    if not os.path.isdir(os.path.join(ROOT, tok.split("/")[0])):
        return False
    return True


class TestDocReferences(unittest.TestCase):

    def test_live_docs_exist(self):
        for doc in LIVE_DOCS:
            self.assertTrue(os.path.exists(os.path.join(ROOT, doc.replace("/", os.sep))),
                            "活文档清单里有不存在的文件: %s" % doc)

    def test_relative_markdown_links_resolve(self):
        bad = []
        for doc in LIVE_DOCS:
            path = os.path.join(ROOT, doc.replace("/", os.sep))
            if not os.path.exists(path):
                continue
            base = os.path.dirname(path)
            for m in LINK_RE.finditer(read_text(path)):
                target = m.group(1).strip()
                if not target or target.startswith(("http://", "https://", "mailto:")):
                    continue
                if not os.path.exists(os.path.normpath(os.path.join(base, target))):
                    bad.append("%s -> %s" % (doc, target))
        self.assertEqual(bad, [], "文档里的相对链接指向不存在的路径: " + " | ".join(bad))

    def test_backticked_repo_paths_exist(self):
        bad = []
        for doc in LIVE_DOCS:
            path = os.path.join(ROOT, doc.replace("/", os.sep))
            if not os.path.exists(path):
                continue
            for m in PATH_RE.finditer(read_text(path)):
                tok = m.group(1)
                if not looks_like_repo_path(tok) or tok in ALLOW:
                    continue
                # 相对仓库根 与 相对该文档所在目录 都试一遍
                a = os.path.join(ROOT, tok.replace("/", os.sep))
                b = os.path.normpath(os.path.join(os.path.dirname(path), tok.replace("/", os.sep)))
                if not os.path.exists(a) and not os.path.exists(b):
                    bad.append("%s -> %s" % (doc, tok))
        self.assertEqual(bad, [], "文档引用的仓库路径不存在（多半是搬家后没回改）: " + " | ".join(bad))


if __name__ == "__main__":
    unittest.main(verbosity=2)
