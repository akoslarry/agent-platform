"""
全自动代码助手平台 — 启动入口

直接运行: python main.py
打包为exe: pyinstaller main.spec
"""

import os
import sys
import webbrowser
import threading
import time


def main():
    # 确保工作目录正确
    os.chdir(os.path.dirname(os.path.abspath(__file__)))

    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8080"))
    url = f"http://{host}:{port}"

    print("=" * 60)
    print(f"  服务地址: http://{host}:{port}")
    print(f"  数据目录: {os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sessions')}")
    print("=" * 60)
    print()
    print("  正在初始化模型...")
    print()

    # 延迟打开浏览器
    def open_browser():
        time.sleep(2.0)
        try:
            webbrowser.open(url)
        except Exception:
            pass

    threading.Thread(target=open_browser, daemon=True).start()

    # 启动服务器
    from server import main as server_main
    server_main()


if __name__ == "__main__":
    main()
