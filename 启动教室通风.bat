@echo off
chcp 65001 >nul
setlocal EnableExtensions
title 教室通风决策系统

rem ==========================================================
rem  教室通风决策系统 · 一键启动（放在仓库根目录双击）
rem  示例：启动教室通风.bat --serial COM5
rem        启动教室通风.bat --port 9000 --no-browser
rem ==========================================================

cd /d "%~dp0"

if not exist "app\desktop.py" goto :no_project

echo.
echo   教室通风决策系统
echo   ========================================
echo.

rem ---- 1. 已经在跑就不再起第二个，直接打开网页 ----
set "RUNNING="
where curl >nul 2>&1 && curl -s -m 2 --fail -o NUL "http://127.0.0.1:8765/api/state" >nul 2>&1 && set "RUNNING=1"
if defined RUNNING goto :already

rem ---- 2. 找 Python：项目 venv 优先，其次 py 启动器，最后 PATH 里的 python ----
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

if defined PYCMD (
    %PYCMD% -c "import sys" >nul 2>&1
    if errorlevel 1 set "PYCMD="
)
if not defined PYCMD goto :no_python

rem ---- 3. 检查依赖 ----
%PYCMD% -c "import PySide6, pyqtgraph, numpy, serial" >nul 2>&1
if errorlevel 1 goto :need_deps

:launch
echo   正在启动：本地网页 + 桌面浮层。
echo   地址 http://127.0.0.1:8765/ ，若被占用会自动换端口，以窗口里打印的为准。
echo   退出：关闭本窗口，或右键点击浮层。
echo.
%PYCMD% -m app.desktop --loop --interval 1 %*
set "RC=%ERRORLEVEL%"
echo.
echo   已退出。
if not "%RC%"=="0" (
    echo   [x] 程序异常退出，退出码 %RC%
    pause
)
exit /b %RC%

:already
echo   检测到系统已经在运行，直接打开网页。
start "" "http://127.0.0.1:8765/"
ping -n 4 127.0.0.1 >nul
exit /b 0

:need_deps
echo   [!] 当前 Python 缺少依赖：PySide6 / pyqtgraph / numpy / pyserial
echo.
echo   请先创建虚拟环境并安装依赖：
echo       py -3.11 -m venv .venv
echo       .venv\Scripts\python.exe -m pip install -r requirements.txt
echo.
pause
exit /b 1

:no_python
if exist "dist\VentMonitor.exe" (
    echo   [!] 没找到可用的 Python，改用本地打包版 VentMonitor.exe
    start "" "%CD%\dist\VentMonitor.exe" %*
    exit /b 0
)
echo   [x] 这台电脑没有可用的 Python。
echo       请安装 Python 3.11 x64，或先执行 py -3.11 -m venv .venv 并安装 requirements.txt。
pause
exit /b 1

:no_project
echo.
echo   [x] 没找到 app\desktop.py，请确认本脚本位于仓库根目录。
pause
exit /b 1
