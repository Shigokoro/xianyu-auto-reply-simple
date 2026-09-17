@echo off
chcp 65001 >nul
set "DATADIR=Z:\_NAS\_config\xianyu-auto-reply-simple-data\data"
set "MARKER=%DATADIR%\manual_slider_mode"
del /q "%MARKER%" >nul 2>&1
if not exist "%MARKER%" (
    echo [OK] 已删除强制人工接管标记，系统回到自动模式。
    echo      注意：若此时仍有 VNC 客户端连着，仍会按人工接管处理 —— 那是另一条判据
    echo      （有 VNC 连接 / 最近 5 分钟内连过）。要彻底回自动，请一并断开 VNC。
) else (
    echo [失败] 标记文件删除失败。请确认 Z: 盘已映射，或手动删除：
    echo   %MARKER%
)
pause
