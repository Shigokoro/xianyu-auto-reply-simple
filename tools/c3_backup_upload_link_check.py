# -*- coding: utf-8 -*-
"""C3 第五刀第 11 段（数据库备份上传）的真实链路核查。

★ 安全边界：**只**打扩展名那一支 —— 它在读文件内容之前就返回，既不落临时文件、
  也不碰 sqlite，更不会换库：

    POST /admin/backup/upload  (文件名 TEST-NOPE.txt)  -> 400 只支持.db格式的数据库文件

★★ 刻意**不**打「内容不是有效 sqlite」那一支：
  空的/残缺的 .db 会走到「缺少表」分支抛 HTTPException(400)，
  而那里的临时文件只在 except sqlite3.Error 里删 —— 缺表这条路径**不删**，
  会在容器工作目录（= 绑定的部署目录）里**泄漏 temp_backup_*.db**。
  已作为发现上报，未擅自修改（超出本次纯函数抽取的范围）。
  本脚本因此额外做一件事：跑完检查部署目录里**没有** temp_backup_* 残留。

用法（容器内）：python3 /app/tools/c3_backup_upload_link_check.py <admin密码>
"""
import glob
import json
import os
import sys
import urllib.error
import urllib.request
import uuid

BASE = "http://127.0.0.1:8090"
PW = sys.argv[1] if len(sys.argv) > 1 else ""
TMP_PATTERN = os.path.join("/app", "temp_backup_*.db")


def call(method, path, token=None, body=None, raw=None, content_type=None):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    hdr = {}
    if data is not None:
        hdr["Content-Type"] = content_type or "application/json"
    if token:
        hdr["Authorization"] = "Bearer " + token
    req = urllib.request.Request(BASE + path, data=data, headers=hdr, method=method)
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return r.status, r.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "ignore")
    except Exception as e:
        return -1, str(e)[:200]


def upload_body(field, filename, content, boundary):
    parts = []
    parts.append(("--" + boundary).encode())
    parts.append(('Content-Disposition: form-data; name="%s"; filename="%s"' % (field, filename)).encode())
    parts.append(b"Content-Type: application/octet-stream")
    parts.append(b"")
    parts.append(content)
    parts.append(("--" + boundary + "--").encode())
    parts.append(b"")
    return b"\r\n".join(parts)


def main():
    fails = []
    before = set(glob.glob(TMP_PATTERN))

    def check(name, cond, detail):
        print("%s%s  %s" % ("OK   " if cond else "!!   ", name, detail))
        if not cond:
            fails.append("%s: %s" % (name, detail))

    st, body = call("POST", "/login", body={"username": "admin", "password": PW})
    tok = json.loads(body).get("token") if st == 200 else None
    print("LOGIN %s token=%s" % (st, "yes" if tok else "no"))
    if not tok:
        return 2

    boundary = "----TEST" + uuid.uuid4().hex
    raw = upload_body("backup_file", "TEST-NOPE.txt", b"not a database", boundary)
    st, body = call("POST", "/admin/backup/upload", token=tok, raw=raw,
                    content_type="multipart/form-data; boundary=" + boundary)
    print("POST /admin/backup/upload (.txt) -> %s %s" % (st, body.strip()[:160]))
    try:
        got = json.loads(body)
    except Exception:
        got = {}
    check("扩展名分支",
          st == 400 and got.get("detail") == "只支持.db格式的数据库文件",
          "逐字面比对（门禁 error_details 里 400 的基线文案）")

    after = set(glob.glob(TMP_PATTERN))
    leaked = sorted(after - before)
    print("部署目录 temp_backup_* 新增: %s" % (leaked or "无"))
    check("无临时文件泄漏", not leaked, "扩展名分支在读内容前就返回，不该产生临时文件")

    print("SKIPPED 大小超限分支（要发 100MB 请求体，收益低）")
    print("SKIPPED 内容不是有效 sqlite / 缺表分支（后者会泄漏 temp_backup_*.db，见文件头说明）")
    print("SKIPPED 真实换库（会替换生产数据库，绝不触发）")
    print("VERDICT=%s FAILS=%s" % ("PASS" if not fails else "FAIL", fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
