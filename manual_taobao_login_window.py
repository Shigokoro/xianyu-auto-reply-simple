"""主动打开淘宝登录页并保持窗口（人工登录窗口）。

用法（在容器内运行，detached）：
    docker exec -d -w /app xianyu-auto-reply-fix \
        sh -c "python3 /app/manual_taobao_login_window.py > /app/logs/manual_taobao_login.log 2>&1"

行为说明：
- 前提：VNC 客户端已连接（人工接管先决条件），未连接则直接退出；
- 使用账号的持久化浏览器画像（与自动流程同一指纹）打开淘宝登录页；
- 窗口保持 XY_MANUAL_LOGIN_TIMEOUT（默认 1800 秒），每 60 秒打印剩余时间与当前 URL；
- VNC 断开（连续 3 次探测不到）或窗口被手动关闭时干净退出；
- 不改动数据库、不影响当前运行的账号会话（非破坏性）；
  若检测到登录完成，仅把 Cookie 快照写入 data/ 目录，等人工确认后再决定是否导入。
"""
import datetime
import json
import os
import sys
import time

sys.path.insert(0, '/app')

LOGIN_URL = os.environ.get('XY_MANUAL_LOGIN_URL', 'https://login.taobao.com/member/login.jhtml')
COOKIE_ID = os.environ.get('XY_MANUAL_LOGIN_ACCOUNT', '言情诗心')


def log(message: str) -> None:
    stamp = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    print(f"[{stamp}] {message}", flush=True)


def main() -> int:
    from db_manager import db_manager
    from utils.xianyu_slider_stealth import XianyuSliderStealth, is_vnc_client_connected

    if not is_vnc_client_connected():
        log("VNC 未连接，人工登录窗口不启动（请先连接 VNC 再触发）")
        return 2

    cookies = db_manager.get_cookie(COOKIE_ID)
    if not cookies:
        log(f"未取到账号 {COOKIE_ID} 的 Cookie，退出")
        return 3

    try:
        timeout_seconds = max(300, int(os.environ.get('XY_MANUAL_LOGIN_TIMEOUT', '1800') or 1800))
    except (TypeError, ValueError):
        timeout_seconds = 1800

    log(f"启动人工登录窗口: account={COOKIE_ID}, 保持时长={timeout_seconds}s, url={LOGIN_URL}")

    slider = XianyuSliderStealth(
        user_id=COOKIE_ID,
        enable_learning=False,
        headless=False,
        initial_cookies=cookies,
        use_account_persistent_profile=True,
    )
    slider.risk_trigger_scene = 'manual_login_window'

    try:
        slider.init_browser()
        # 登录窗口尺寸适配 VNC 屏幕（Xvfb 默认 1920x1080），避免窗口比屏幕大导致
        # 登录表单被截到可见区域之外。可用 XY_MANUAL_WINDOW_SIZE=宽x高 覆盖。
        window_size = os.environ.get('XY_MANUAL_WINDOW_SIZE', '1880x980').strip().lower()
        try:
            width_text, height_text = window_size.split('x', 1)
            viewport_width = max(800, min(2560, int(width_text)))
            viewport_height = max(600, min(1440, int(height_text)))
            slider.page.set_viewport_size({'width': viewport_width, 'height': viewport_height})
            log(f"登录窗口尺寸已设为 {viewport_width}x{viewport_height}（适配 VNC 屏幕）")
        except Exception as size_error:
            log(f"设置窗口尺寸失败（继续使用默认尺寸）: {size_error}")
        try:
            slider.page.goto(LOGIN_URL, wait_until='domcontentloaded', timeout=30000)
        except Exception as goto_error:
            log(f"打开登录页异常（继续保持窗口）: {goto_error}")

        deadline = time.time() + timeout_seconds
        last_report = 0.0
        vnc_miss = 0
        # 默认不做任何页面探测：探针会在页面间导航并把登录页带跑。
        # 需要检测登录完成时可设 XY_MANUAL_LOGIN_PROBE=1。
        enable_probe = os.environ.get('XY_MANUAL_LOGIN_PROBE', '').strip().lower() in {'1', 'true', 'yes', 'on'}
        login_done = False

        while time.time() < deadline:
            now = time.time()
            if now - last_report >= 60:
                last_report = now
                try:
                    current_url = slider.page.url
                except Exception:
                    current_url = 'n/a'
                log(f"窗口保持中，剩余 {max(0, int(deadline - now))} 秒 | 当前URL: {current_url}")

            if not is_vnc_client_connected():
                vnc_miss += 1
                if vnc_miss >= 3:
                    log("VNC 已断开，关闭人工登录窗口")
                    break
            else:
                vnc_miss = 0

            try:
                if slider.page.is_closed():
                    log("浏览器窗口已被关闭，退出")
                    break
                if enable_probe and not login_done:
                    try:
                        ok, _probe_page, _probe_cookies = slider._probe_context_login_success(
                            slider.context, fallback_page=slider.page
                        )
                    except Exception:
                        ok = False
                    if ok:
                        login_done = True
                        try:
                            snapshot = slider._snapshot_context_cookies(
                                slider.context,
                                page=slider.page,
                                preferred_domain_suffixes=('goofish.com', 'taobao.com'),
                            )
                            stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
                            path = f"/app/data/manual_login_cookies_{stamp}.json"
                            with open(path, 'w', encoding='utf-8') as handle:
                                json.dump(snapshot, handle, ensure_ascii=False, indent=2)
                            log(f"检测到登录完成，Cookie 快照已写入 {path}（未自动导入，等待确认）")
                        except Exception as snap_error:
                            log(f"登录完成但快照写入失败: {snap_error}")
            except Exception as loop_error:
                log(f"窗口保持循环异常: {loop_error}")

            time.sleep(2)

        log("人工登录窗口结束，关闭浏览器")
    finally:
        try:
            slider.close_browser()
        except Exception as close_error:
            log(f"关闭浏览器异常: {close_error}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
