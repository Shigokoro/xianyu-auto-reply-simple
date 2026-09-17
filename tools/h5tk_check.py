# -*- coding: utf-8 -*-
"""检查 _m_h5_tk / _m_h5_tk_enc 的配对状态（不打印明文，只看存在性与长度）。"""
import os, sys, sqlite3
sys.path.insert(0, "/app")          # 容器内以脚本方式运行时，项目根不在 sys.path
from kernel.xianyu_utils import trans_cookies
DB = os.environ.get("DB_PATH", "/app/data/xianyu_data.db")
con = sqlite3.connect("file:%s?mode=ro" % DB, uri=True)
row = con.execute("SELECT id, value FROM cookies WHERE id = ?", ("言情诗心",)).fetchone()
print("账号:", row[0])
ck = trans_cookies(row[1])
print("cookie 总数:", len(ck))
for k in ("_m_h5_tk", "_m_h5_tk_enc", "unb", "cookie2", "sgcookie", "cna", "t", "uc1", "uc3", "uc4", "x5sec"):
    v = ck.get(k)
    if v is None:
        print("  %-14s 缺失" % k)
    else:
        print("  %-14s 长度=%-5d 形如=%s" % (k, len(v), (v[:10] + "..." + v[-6:]) if len(v) > 20 else v))
tk = ck.get("_m_h5_tk") or ""
if "_" in tk:
    plain, _, expire = tk.partition("_")
    print()
    print("  _m_h5_tk 明文 token 长度:", len(plain))
    print("  _m_h5_tk 携带的 expireTime:", expire)
import time
print("  当前时间戳(ms):", int(time.time() * 1000))
