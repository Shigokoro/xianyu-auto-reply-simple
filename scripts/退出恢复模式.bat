@echo off
chcp 65001 >nul
echo 退出人工接管模式，二选一：
echo   1. 断开 VNC 客户端 —— 人工接管的判据之一是「有 VNC 客户端连接」；
echo   2. 若你用过 XY_ENABLE_AUTO_SLIDER=0，把它改回 1 并重启容器。
echo.
REM ★ 2026-09-17 订正：原脚本删除 data\manual_slider_mode 标记文件 —— 那是**空操作**，
REM   代码里没有任何地方读它（核实：XianyuAutoAsync.py:8107）。已移除该动作。
REM   原先失败分支里打印的 Z:\_NAS\_config\xianyu-auto-reply-fix\... 也是改名前的旧路径。
echo.
pause
