@echo off
chcp 65001 >nul
echo ============================================
echo   xianyu 人工滑块接管 - 启用恢复模式
echo ============================================
echo.
copy /y NUL "%~dp0data\manual_slider_mode" >nul 2>&1
if exist "%~dp0data\manual_slider_mode" (
    echo [OK] 已创建 data\manual_slider_mode 标记文件
) else (
    echo [失败] 无法创建标记文件，请检查权限
    pause
    exit /b 1
)
echo.
echo 下一步操作：
echo   1. 打开 Web 管理界面 http://10.0.0.1:8090
echo      在账号列表把「言情诗心」切换为启用
echo   2. 用 VNC 客户端连接 10.0.0.1:8092 （无密码）
echo      等待验证码/滑块窗口弹出
echo   3. 手动拖动滑块完成验证
echo   4. 验证成功后双击「退出恢复模式.bat」删除标记文件，
echo      系统恢复自动滑块模式
echo.
pause
