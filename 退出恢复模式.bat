@echo off
chcp 65001 >nul
del /q "%~dp0data\manual_slider_mode" >nul 2>&1
if not exist "%~dp0data\manual_slider_mode" (
    echo [OK] 已退出人工接管模式，恢复自动滑块
) else (
    echo [失败] 标记文件删除失败，请手动删除：
    echo   Z:\_NAS\_config\xianyu-auto-reply-fix\data\manual_slider_mode
)
pause
