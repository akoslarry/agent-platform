@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================================
echo   智能编程助手 — 问答 ^& 代码生成
echo ============================================================
echo.

set VENV_PYTHON=C:\programing\langchain-course\.venv\Scripts\python.exe

if not exist "%VENV_PYTHON%" (
    echo [错误] 未找到 Python 虚拟环境
    echo 路径: %VENV_PYTHON%
    pause
    exit /b 1
)

echo 也可以直接双击 exe 文件一键启动
echo.
echo 正在启动服务器... http://127.0.0.1:8080
echo 按 Ctrl+C 停止服务器
echo.

"%VENV_PYTHON%" main.py

pause
