"""
会话管理器 — SQLite 元数据 + JSON 消息存储 + 文件系统隔离
每个会话拥有独立的 generated_code/ 目录和 messages.jsonl
会话目录以时间戳命名（YYYYMMDDHHMMSS_xxxx），与用户工作区惯例一致
"""

import os
import json
import sqlite3
import uuid
import shutil
from datetime import datetime
from typing import Optional

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SESSIONS_DIR = os.path.join(BASE_DIR, "sessions")
DB_PATH = os.path.join(BASE_DIR, "sessions.db")

os.makedirs(SESSIONS_DIR, exist_ok=True)


def _get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    """初始化数据库表"""
    conn = _get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sessions (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            status TEXT DEFAULT 'active',
            generated_files TEXT DEFAULT '[]'
        )
    """)
    conn.commit()
    conn.close()


def _generate_session_id() -> str:
    """生成基于时间戳的会话ID：YYYYMMDDHHMMSS_xxxx"""
    ts = datetime.now().strftime("%Y%m%d%H%M%S")
    suffix = uuid.uuid4().hex[:4]
    return f"{ts}_{suffix}"


def create_session(title: str = "新对话") -> dict:
    """创建新会话，返回会话信息。会话目录以时间戳命名（YYYYMMDDHHMMSS_xxxx）。"""
    session_id = _generate_session_id()
    now = datetime.now().isoformat()

    conn = _get_db()
    conn.execute(
        "INSERT INTO sessions (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
        (session_id, title, now, now),
    )
    conn.commit()
    conn.close()

    # 创建会话目录 — 按时间戳命名的工作空间
    session_dir = os.path.join(SESSIONS_DIR, session_id)
    code_dir = os.path.join(session_dir, "generated_code")
    os.makedirs(code_dir, exist_ok=True)

    # 初始化空 messages.jsonl
    messages_path = os.path.join(session_dir, "messages.jsonl")
    with open(messages_path, "w", encoding="utf-8") as f:
        pass

    return {
        "id": session_id,
        "title": title,
        "created_at": now,
        "updated_at": now,
        "status": "active",
        "message_count": 0,
        "session_dir": session_dir,
        "code_dir": code_dir,
    }


def list_sessions() -> list[dict]:
    """列出所有会话，按更新时间倒序"""
    conn = _get_db()
    rows = conn.execute(
        "SELECT * FROM sessions ORDER BY updated_at DESC"
    ).fetchall()
    conn.close()

    result = []
    for row in rows:
        session_dir = os.path.join(SESSIONS_DIR, row["id"])
        msg_count = 0
        msg_path = os.path.join(session_dir, "messages.jsonl")
        if os.path.exists(msg_path):
            with open(msg_path, "r", encoding="utf-8") as f:
                msg_count = sum(1 for _ in f)
        result.append({
            "id": row["id"],
            "title": row["title"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "status": row["status"],
            "message_count": msg_count,
        })
    return result


def get_session(session_id: str) -> Optional[dict]:
    """获取单个会话信息"""
    conn = _get_db()
    row = conn.execute(
        "SELECT * FROM sessions WHERE id = ?", (session_id,)
    ).fetchone()
    conn.close()

    if not row:
        return None

    session_dir = os.path.join(SESSIONS_DIR, session_id)
    msg_count = 0
    msg_path = os.path.join(session_dir, "messages.jsonl")
    if os.path.exists(msg_path):
        with open(msg_path, "r", encoding="utf-8") as f:
            msg_count = sum(1 for _ in f)

    return {
        "id": row["id"],
        "title": row["title"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "status": row["status"],
        "message_count": msg_count,
        "generated_files": json.loads(row["generated_files"]),
    }


def update_session_title(session_id: str, title: str):
    """更新会话标题"""
    conn = _get_db()
    conn.execute(
        "UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?",
        (title, datetime.now().isoformat(), session_id),
    )
    conn.commit()
    conn.close()


def update_session_status(session_id: str, status: str):
    """更新会话状态"""
    conn = _get_db()
    conn.execute(
        "UPDATE sessions SET status = ?, updated_at = ? WHERE id = ?",
        (status, datetime.now().isoformat(), session_id),
    )
    conn.commit()
    conn.close()


def add_generated_file(session_id: str, filepath: str):
    """记录生成的文件路径"""
    conn = _get_db()
    row = conn.execute(
        "SELECT generated_files FROM sessions WHERE id = ?", (session_id,)
    ).fetchone()
    if row:
        files = json.loads(row["generated_files"])
        if filepath not in files:
            files.append(filepath)
        conn.execute(
            "UPDATE sessions SET generated_files = ?, updated_at = ? WHERE id = ?",
            (json.dumps(files), datetime.now().isoformat(), session_id),
        )
    conn.commit()
    conn.close()


def add_message(session_id: str, role: str, content: str, msg_type: str = "text",
                phase: str = "", metadata: dict = None):
    """向会话添加一条消息"""
    session_dir = os.path.join(SESSIONS_DIR, session_id)
    msg_path = os.path.join(session_dir, "messages.jsonl")

    msg = {
        "role": role,
        "content": content,
        "type": msg_type,
        "phase": phase,
        "timestamp": datetime.now().isoformat(),
        "metadata": metadata or {},
    }

    with open(msg_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(msg, ensure_ascii=False) + "\n")

    # 如果是用户的第一条消息，用它来更新标题
    if role == "user":
        conn = _get_db()
        row = conn.execute(
            "SELECT COUNT(*) as cnt FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
        # 使用前30字作为标题
        title = content[:30].replace("\n", " ")
        conn.execute(
            "UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?",
            (title, datetime.now().isoformat(), session_id),
        )
        conn.commit()
        conn.close()


def get_messages(session_id: str) -> list[dict]:
    """获取会话的所有消息"""
    session_dir = os.path.join(SESSIONS_DIR, session_id)
    msg_path = os.path.join(session_dir, "messages.jsonl")

    if not os.path.exists(msg_path):
        return []

    messages = []
    with open(msg_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                messages.append(json.loads(line))
    return messages


def get_session_dir(session_id: str) -> str:
    """获取会话的工作目录路径"""
    return os.path.join(SESSIONS_DIR, session_id)


def get_code_dir(session_id: str) -> str:
    """获取会话的代码输出目录"""
    code_dir = os.path.join(SESSIONS_DIR, session_id, "generated_code")
    os.makedirs(code_dir, exist_ok=True)
    return code_dir


def delete_session(session_id: str) -> bool:
    """删除会话及其所有数据"""
    conn = _get_db()
    conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
    conn.commit()
    conn.close()

    session_dir = os.path.join(SESSIONS_DIR, session_id)
    if os.path.exists(session_dir):
        shutil.rmtree(session_dir)
    return True


# 初始化
init_db()
