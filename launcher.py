"""
全自动代码助手平台 — 启动器
编译为 exe 后双击即可启动平台。
"""

import os
import sys
import subprocess
import time

# ── 配置文件搜索顺序 ──
# 1. launcher.exe 同级目录下的 main.py（推荐：exe放在agent-platform目录下）
# 2. 环境变量 AGENT_PLATFORM_DIR
# ────────────────────────

def find_app_dir():
    """查找 agent-platform 主目录"""
    # 方法1: exe自身所在目录
    exe_dir = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, 'frozen', False) else __file__))
    
    main_py = os.path.join(exe_dir, "main.py")
    if os.path.exists(main_py):
        return exe_dir
    
    # 方法2: 环境变量
    env_dir = os.environ.get("AGENT_PLATFORM_DIR", "")
    if env_dir and os.path.exists(os.path.join(env_dir, "main.py")):
        return env_dir
    
    return None


def find_python():
    """查找包含所有依赖的 Python 解释器"""
    # 方法1: 硬编码的 venv 路径
    venv_python = r"C:\programing\langchain-course\.venv\Scripts\python.exe"
    if os.path.exists(venv_python):
        return venv_python
    
    # 方法2: 环境变量
    env_python = os.environ.get("AGENT_PLATFORM_PYTHON", "")
    if env_python and os.path.exists(env_python):
        return env_python
    
    # 方法3: 系统默认python
    return sys.executable


def main():
    print("=" * 60)
    print("  Agent Platform Launcher - 智能编程助手")
    print("=" * 60)
    print()
    
    # 查找应用目录
    app_dir = find_app_dir()
    if app_dir is None:
        print("[错误] 未找到 main.py")
        print("请将 全自动代码助手.exe 放在 agent-platform 目录下")
        print("或设置环境变量 AGENT_PLATFORM_DIR 指向该目录")
        print()
        print("按 Enter 退出...", end="")
        input()
        sys.exit(1)
    
    print(f"[信息] 应用目录: {app_dir}")
    
    # 查找Python
    python_exe = find_python()
    print(f"[信息] Python: {python_exe}")
    
    # 验证依赖
    try:
        result = subprocess.run(
            [python_exe, "-c", "import fastapi, uvicorn; print('OK')"],
            capture_output=True, text=True, timeout=10
        )
        if result.returncode != 0:
            print("[错误] Python环境缺少必要依赖 (fastapi, uvicorn)")
            print(f"详情: {result.stderr}")
            print()
            print("按 Enter 退出...", end="")
            input()
            sys.exit(1)
    except Exception as e:
        print(f"[错误] 无法验证Python环境: {e}")
        print()
        print("按 Enter 退出...", end="")
        input()
        sys.exit(1)
    
    print(f"[信息] 依赖检查通过")
    print()
    print("正在启动服务器...")
    print("浏览器将自动打开 http://127.0.0.1:8080")
    print("关闭此窗口或按 Ctrl+C 停止服务器")
    print("=" * 60)
    print()
    
    # 启动服务
    os.chdir(app_dir)
    try:
        process = subprocess.run(
            [python_exe, "main.py"],
            cwd=app_dir
        )
        sys.exit(process.returncode)
    except KeyboardInterrupt:
        print()
        print("服务器已停止。")
    except Exception as e:
        print(f"[错误] 启动失败: {e}")
        print()
        print("按 Enter 退出...", end="")
        input()
        sys.exit(1)


if __name__ == "__main__":
    main()
