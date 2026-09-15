"""S1-P2 验收门：内核搬迁后的功能烟测。

内核文件是逐行核对过的原样搬迁（只有 2 行 import 变化），这里再验证:
  1) 五个模块能从 kernel.* 正常导入
  2) 关键入口符号都在
  3) 纯函数行为正确（不依赖浏览器 / 真实账号）

滑块的端到端验证需要真实账号，不在本测试范围内。
"""
import os
import sys

# 允许直接 "python3 tests/xxx.py" 运行：把项目根目录放进 sys.path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main() -> int:
    failures = []

    # ---- 1) imports ----
    try:
        from kernel import time_utils, xianyu_utils, slider_fallback, slider_stealth, slider_orchestrator
    except Exception as exc:  # noqa: BLE001
        print("IMPORT FAILED:", repr(exc))
        return 1
    print("  OK  kernel.{time_utils,xianyu_utils,slider_fallback,slider_stealth,slider_orchestrator}")

    # ---- 2) public symbols the rest of the app imports ----
    symbols = [
        (slider_stealth, ["XianyuSliderStealth", "concurrency_manager", "is_vnc_client_connected"]),
        (slider_fallback, ["DrissionHandler"]),
        (slider_orchestrator, ["run_slider_with_fallback", "run_slider_async_with_fallback"]),
        (xianyu_utils, ["generate_sign", "trans_cookies", "generate_device_id"]),
        (time_utils, ["parse_db_timestamp", "parse_local_datetime_text_to_db_utc"]),
    ]
    for mod, names in symbols:
        for n in names:
            if not hasattr(mod, n):
                failures.append("missing symbol %s.%s" % (mod.__name__, n))
    if not failures:
        print("  OK  all expected kernel symbols present")

    # ---- 3) pure-function behaviour ----
    try:
        a = xianyu_utils.generate_sign("1700000000000", "token123", '{"a":1}')
        b = xianyu_utils.generate_sign("1700000000000", "token123", '{"a":1}')
        assert a == b, "generate_sign not deterministic"
        assert len(a) == 32, "generate_sign should be 32 hex chars, got %r" % a
        print("  OK  generate_sign deterministic -> " + a)
    except Exception as exc:  # noqa: BLE001
        failures.append("generate_sign: %r" % exc)

    try:
        c = xianyu_utils.trans_cookies("unb=123; cookie2=abc; _m_h5_tk=xyz_1700000000000")
        assert c.get("unb") == "123", c
        assert c.get("_m_h5_tk") == "xyz_1700000000000", c
        print("  OK  trans_cookies -> %d keys" % len(c))
    except Exception as exc:  # noqa: BLE001
        failures.append("trans_cookies: %r" % exc)

    try:
        ts = time_utils.parse_db_timestamp("2026-01-02 03:04:05")
        assert ts is not None, "parse_db_timestamp returned None"
        print("  OK  parse_db_timestamp -> %r" % (ts,))
    except Exception as exc:  # noqa: BLE001
        failures.append("parse_db_timestamp: %r" % exc)

    try:
        d = xianyu_utils.generate_device_id("somecookievalue")
        assert isinstance(d, str) and len(d) >= 5, d
        print("  OK  generate_device_id -> %s..." % d[:12])
    except Exception as exc:  # noqa: BLE001
        failures.append("generate_device_id: %r" % exc)

    print("")
    if failures:
        print("KERNEL SMOKE TEST: %d FAILURE(S)" % len(failures))
        for f in failures:
            print("   - " + f)
        return 1
    print("KERNEL SMOKE TEST: ALL PASSED")
    return 0

if __name__ == "__main__":
    sys.exit(main())
