@echo off
chcp 65001 >nul
echo ============================================
echo   xianyu 人工滑块接管 - 启用恢复模式
echo ============================================
echo.
REM 强制人工开关的标记文件。宿主上就是这个路径；容器内看到的是 /app/data/manual_slider_mode
REM （data/ 是 bind 挂载，两者是同一个文件）。代码实现见 kernel/slider_stealth.py 的
REM is_manual_slider_forced()，判定优先级最高（压过 XY_ENABLE_AUTO_SLIDER 与 VNC 状态）。
set "DATADIR=Z:\_NAS\_config\xianyu-auto-reply-simple-data\data"
set "MARKER=%DATADIR%\manual_slider_mode"

if not exist "%DATADIR%" (
    echo [失败] 找不到数据目录：%DATADIR%
    echo        请确认 Z: 盘已映射；数据目录若在别处，改本脚本顶部的 DATADIR。
    pause
    exit /b 1
)
copy /y NUL "%MARKER%" >nul 2>&1
if exist "%MARKER%" (
    echo [OK] 已创建强制人工接管标记：
    echo      %MARKER%
    echo      应用在下一次滑块判定时即进入人工模式，**无需重启容器**。
) else (
    echo [失败] 无法创建标记文件，请检查权限。
    pause
    exit /b 1
)
echo.
echo 下一步：
echo   1. 打开 Web 管理界面 http://10.0.0.1:8090，把账号「言情诗心」切换为启用
echo   2. 用 VNC 客户端连接 10.0.0.1:8092 （无密码），等待验证码/滑块窗口弹出
echo   3. 手动拖动滑块完成验证
echo   4. 完成后双击「退出恢复模式.bat」删除标记，系统回到自动模式
echo.
pause
