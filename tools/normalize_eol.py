import os, sys
root = sys.argv[1]
dry = "--apply" not in sys.argv
fixed = []
for dp, dn, fn in os.walk(root):
    dn[:] = [d for d in dn if d not in (".git", "__pycache__", "data", "logs", "node_modules")]
    for n in fn:
        if not n.endswith((".py", ".js", ".html", ".css", ".json", ".md", ".txt", ".yml", ".yaml", ".sh")):
            continue
        p = os.path.join(dp, n)
        try:
            b = open(p, "rb").read()
        except Exception:
            continue
        if b.count(b"\r\n") == 0:
            continue
        fixed.append((os.path.relpath(p, root), b.count(b"\r\n")))
        if not dry:
            open(p, "wb").write(b.replace(b"\r\n", b"\n"))
print("含 CRLF 的文件: %d" % len(fixed))
for rel, c in sorted(fixed, key=lambda x: -x[1])[:25]:
    print("  %-46s CRLF=%d" % (rel, c))
print("（%s）" % ("dry-run" if dry else "已写盘"))