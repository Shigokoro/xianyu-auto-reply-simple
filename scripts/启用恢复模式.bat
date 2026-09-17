@echo off
chcp 65001 >nul
echo ============================================
echo   xianyu 人工滑块接管 - 启用恢复模式
echo ============================================
echo.
REM ★ 2026-09-17 订正：本脚本原先创建 data\manual_slider_mode 标记文件 —— 那是**空操作**，
REM   代码里没有任何地方读它（核实：XianyuAutoAsync.py:8107 _is_manual_slider_takeover_active）。
REM   人工接管的真实判据只有两条：环境变量 XY_ENABLE_AUTO_SLIDER，或 VNC 客户端连接状态。
echo 启用人工接管，二选一：
echo   A) 用 VNC 客户端连接 10.0.0.1:8092（无密码）并**保持在线** —— 推荐，立即生效
echo   B) 给容器设环境变量 XY_ENABLE_AUTO_SLIDER=0 后重启容器（硬开关）
echo.
echo 下一步：
echo   1. 打开 Web 管理界面 http://10.0.0.1:8090，把账号「言情诗心」切换为启用
echo   2. 在 VNC 里等待验证码/滑块窗口弹出（10 分钟倒计时）
echo   3. 手动拖动滑块完成验证
echo   4. 完成后断开 VNC（或把 XY_ENABLE_AUTO_SLIDER 改回 1），系统即回到自动模式
echo.
pause
