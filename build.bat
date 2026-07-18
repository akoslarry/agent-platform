@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================================
echo   全自动代码助手平台 — 构建脚本
echo ============================================================
echo.
echo   [1] 轻量启动器 exe (推荐 ~8MB ~30秒)
echo       一键启动，依赖虚拟环境中的 Python
echo.
echo   [2] 完整独立 exe (~800MB ~15分钟)
echo       完全不依赖外部 Python 环境
echo.
echo   [0] 退出
echo.
set /p choice="请选择 (1/2/0): "

if "%choice%"=="1" goto build_launcher
if "%choice%"=="2" goto build_full
goto end

:build_launcher
echo.
echo === 构建轻量启动器 ===
set VENV_PYTHON=C:\programing\langchain-course\.venv\Scripts\python.exe

if not exist "%VENV_PYTHON%" (
    echo [错误] 未找到虚拟环境: %VENV_PYTHON%
    pause
    exit /b 1
)

"%VENV_PYTHON%" -m PyInstaller launcher.spec --clean --noconfirm

if %errorlevel% equ 0 (
    copy /Y "dist\启动全自动代码助手.exe" "启动全自动代码助手.exe" >nul
    echo.
    echo ============================================================
    echo   ✅ 构建成功！
    echo   双击: 启动全自动代码助手.exe
    echo ============================================================
)
goto end

:build_full
echo.
echo === 构建完整独立包（耗时较长，请耐心等待）===
set VENV_PYTHON=C:\programing\langchain-course\.venv\Scripts\python.exe

if not exist "%VENV_PYTHON%" (
    echo [错误] 未找到虚拟环境: %VENV_PYTHON%
    pause
    exit /b 1
)

"%VENV_PYTHON%" -m PyInstaller main.spec --clean --noconfirm

if %errorlevel% equ 0 (
    echo.
    echo ============================================================
    echo   ✅ 完整构建成功！
    echo   可执行文件: dist\全自动代码助手\全自动代码助手.exe
    echo ============================================================
)

:end
pause
