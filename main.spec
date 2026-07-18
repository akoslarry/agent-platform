# -*- mode: python ; coding: utf-8 -*-

"""
PyInstaller 打包配置
构建命令: pyinstaller main.spec
"""

import os
import sys

block_cipher = None

# 收集 agent_runner 和 session_manager 作为隐藏导入
hidden_imports = [
    'session_manager',
    'agent_runner',
    'langchain',
    'langchain.chat_models',
    'langchain.agents',
    'langchain.agents.middleware',
    'langchain.agents.middleware.types',
    'langchain.messages',
    'langchain.tools',
    'langgraph',
    'langgraph.types',
    'langgraph.checkpoint.memory',
    'fastapi',
    'uvicorn',
    'uvicorn.loops',
    'uvicorn.loops.auto',
    'uvicorn.protocols',
    'uvicorn.protocols.http',
    'uvicorn.protocols.http.auto',
    'dotenv',
    'asyncio',
    'json',
    'sqlite3',
]

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('static', 'static'),
    ],
    hiddenimports=hidden_imports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='全自动代码助手',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,  # 显示控制台窗口用于查看日志
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,  # 可替换为自定义图标路径
)
