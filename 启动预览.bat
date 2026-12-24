@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"

set "PYCMD="
if exist ".venv\Scripts\python.exe" set "PYCMD=".\.venv\Scripts\python.exe""
if not defined PYCMD (
    where py >nul 2>&1
    if not errorlevel 1 set "PYCMD=py -3.11"
)
if not defined PYCMD (
    where python >nul 2>&1
    if not errorlevel 1 set "PYCMD=python"
)
if not defined PYCMD (
    echo [x] 未找到 Python 3.11，请先创建 .venv 并安装 requirements.txt。
    pause
    exit /b 1
)

echo.
echo  教室通风 · 预览（24 h 仿真样例，非实测）
echo  --------------------------------------------
echo  网页：http://127.0.0.1:8770/
echo  浮层：屏幕顶部；左键开页/唤起，右键退出
echo  关闭本窗口或按 Ctrl+C 结束
echo  --------------------------------------------
echo.
%PYCMD% -m app.desktop --replay tests\fixtures\good_24h.csv --interval 0.5 --preload 480 --loop --port 8770
echo.
echo  程序已退出。按任意键关闭本窗口。
pause >nul
