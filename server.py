"""
FastAPI 服务器 — REST API + SSE 流式推送 + 静态文件服务
"""

import asyncio
import json
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse, FileResponse
import uvicorn
import os

import session_manager as sm
from agent_runner import run_agent_workflow

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")

# ── 活跃运行中的会话跟踪 ──
_active_runs: dict[str, asyncio.Task] = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    sm.init_db()
    yield
    # 清理活跃任务
    for sid, task in _active_runs.items():
        task.cancel()
    _active_runs.clear()


app = FastAPI(
    title="全自动代码助手平台",
    description="多Agent代码生成平台 — 架构师+代码工程师+测试工程师协同工作",
    version="1.0.0",
    lifespan=lifespan,
)


# ============================================================
# Session API
# ============================================================

@app.get("/api/sessions")
async def api_list_sessions():
    """列出所有会话"""
    sessions = sm.list_sessions()
    return {"sessions": sessions}


@app.post("/api/sessions")
async def api_create_session(req: Request):
    """创建新会话"""
    body = {}
    try:
        body = await req.json()
    except:
        pass
    title = body.get("title", "新对话")
    session = sm.create_session(title)
    return {"session": session}


@app.get("/api/sessions/{session_id}")
async def api_get_session(session_id: str):
    """获取单个会话详情"""
    session = sm.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="会话不存在")
    messages = sm.get_messages(session_id)
    return {"session": session, "messages": messages}


@app.delete("/api/sessions/{session_id}")
async def api_delete_session(session_id: str):
    """删除会话"""
    # 如果正在运行，先取消
    if session_id in _active_runs:
        _active_runs[session_id].cancel()
        del _active_runs[session_id]
    sm.delete_session(session_id)
    return {"ok": True}


@app.patch("/api/sessions/{session_id}")
async def api_update_session(session_id: str, req: Request):
    """更新会话标题"""
    body = await req.json()
    title = body.get("title", "")
    if title:
        sm.update_session_title(session_id, title)
    return {"ok": True}


@app.get("/api/sessions/{session_id}/messages")
async def api_get_messages(session_id: str):
    """获取会话的所有消息"""
    session = sm.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="会话不存在")
    messages = sm.get_messages(session_id)
    return {
        "session": session,
        "messages": messages,
    }


# ============================================================
# Agent 执行 API (POST + SSE 流式一体化端点)
# ============================================================

@app.post("/api/sessions/{session_id}/execute")
async def api_execute_and_stream(session_id: str, req: Request):
    """
    一体化端点：接收用户消息 + 返回 SSE 流式事件

    前端直接 fetch POST 此端点，通过 ReadableStream 读取 SSE 事件。
    """
    body = await req.json()
    user_message = body.get("message", "")

    if not user_message.strip():
        raise HTTPException(status_code=400, detail="消息不能为空")

    session = sm.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="会话不存在")

    if session_id in _active_runs and not _active_runs[session_id].done():
        raise HTTPException(status_code=409, detail="该会话已有任务在运行中")

    sm.update_session_status(session_id, "running")

    event_queue: asyncio.Queue = asyncio.Queue()

    async def generate():
        task = asyncio.create_task(
            run_agent_workflow(session_id, user_message, event_queue)
        )
        _active_runs[session_id] = task

        try:
            while True:
                try:
                    event = await asyncio.wait_for(event_queue.get(), timeout=30.0)
                except asyncio.TimeoutError:
                    yield f": heartbeat\n\n"
                    # 检查任务是否已完成
                    if task.done():
                        exc = task.exception()
                        if exc:
                            yield f"data: {json.dumps({'type': 'error', 'message': str(exc)}, ensure_ascii=False)}\n\n"
                        break
                    continue

                if event is None:
                    break

                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

        except asyncio.CancelledError:
            pass
        finally:
            yield "data: [DONE]\n\n"
            # 清理
            if session_id in _active_runs:
                del _active_runs[session_id]

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ============================================================
# 静态文件服务
# ============================================================

@app.get("/")
async def serve_index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


# ============================================================
# 启动入口
# ============================================================

def main():
    """启动服务器"""
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8080"))
    print("=" * 60)
    print(f"  服务地址: http://{host}:{port}")
    print(f"  数据目录: {sm.SESSIONS_DIR}")
    print("=" * 60)
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
