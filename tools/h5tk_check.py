# -*- coding: utf-8 -*-
"""检查 _m_h5_tk / _m_h5_tk_enc 的配对状态（不打印明文，只看存在性/长度/结构）。

★ 教训：第一版直接 SQL 读 cookies.value —— 那是 **Fernet 密文**（db_manager 用
  _secret_encryption.key 加密存储），trans_cookies 解出 "总数 1、全部缺失" 的假象。
  必须走应用自己的访问器 db_manager.get_cookie()，它负责解密。
  这条正对应设计要求第 0 条：结论必须来自可信取数路径，不能拿原始存储当事实。
"""
import os, sys, time
sys.path.insert(0, "/app")
from db_manager import db_manager
from kernel.xianyu_utils import trans_cookies

CID = sys.argv[1] if len(sys.argv) > 1 else "言情诗心"
raw = db_manager.get_cookie(CID)
print("账号:", CID)
print("解密后 cookie 串长度:", len(raw) if raw else 0)
ck = trans_cookies(raw or "")
print("cookie 键数:", len(ck))
for k in ("_m_h5_tk", "_m_h5_tk_enc", "unb", "cookie2", "sgcookie", "cna", "t", "uc1", "uc3", "uc4", "x5sec"):
    v = ck.get(k)
    print("  %-14s %s" % (k, "缺失" if v is None else "长度=%d" % len(v)))
tk = ck.get("_m_h5_tk") or ""
if "_" in tk:
    plain, _, expire = tk.partition("_")
    now_ms = int(time.time() * 1000)
    print()
    print("  _m_h5_tk 明文 token 长度:", len(plain))
    print("  _m_h5_tk 自带 expireTime:", expire)
    print("  当前时间戳(ms)        :", now_ms)
    try:
        exp = int(expire)
        delta = (exp - now_ms) / 1000.0
        print("  => token %s（差 %+.1f 秒）" % ("已过期" if exp < now_ms else "未过期", delta))
    except ValueError:
        print("  => expireTime 非数字，无法判断")
print()
print("  _m_h5_tk_enc 存在:", "_m_h5_tk_enc" in ck, "（服务端用它反查明文 token 是否自己签发）")
