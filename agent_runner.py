"""
Agent 异步工作流 — 支持流式输出、Q&A 对话、代码生成双模式
使用 contextvars 实现多会话隔离（并发安全）
"""

import os
import sys
import asyncio
import json
from datetime import datetime
from contextvars import ContextVar
from typing import Any, Callable

# ── LangChain / LangGraph 核心 ──
from langchain.chat_models import init_chat_model
from langchain.agents import create_agent, AgentState
from langchain.agents.middleware import AgentMiddleware
from langchain.agents.middleware.types import ModelCallResult, ToolCallRequest
from langchain.messages import AIMessage, HumanMessage, ToolMessage
from langchain.tools import tool, ToolRuntime
from langgraph.types import Command
from langgraph.checkpoint.memory import InMemorySaver
from dotenv import load_dotenv

# ── 会话管理 ──
import session_manager as sm

# ── 环境加载 ──
load_dotenv()

# ── 会话上下文 ──
current_output_dir: ContextVar[str] = ContextVar("output_dir", default="")
current_event_queue: ContextVar[asyncio.Queue] = ContextVar("event_queue")
current_session_id: ContextVar[str] = ContextVar("session_id", default="")


async def push_event(event: dict):
    """向当前会话的事件队列推送事件"""
    try:
        q = current_event_queue.get()
        await q.put(event)
    except LookupError:
        pass


# ============================================================
# ProjectState
# ============================================================
class ProjectState(AgentState):
    requirements: str
    architecture_doc: str
    code_implementation: str
    implementation_details: str
    test_report: str
    iteration_count: int
    completion_status: str
    is_qa_mode: bool          # True = 问答模式, False = 代码生成模式


# ============================================================
# 流式推送 Middleware
# ============================================================
class StreamingMiddleware(AgentMiddleware):
    """扩展日志中间件，增加 SSE 事件推送"""

    def __init__(self):
        super().__init__()
        self.model_call_count = 0
        self.tool_call_count = 0

    async def awrap_model_call(self, request, handler: Callable) -> ModelCallResult:
        self.model_call_count += 1
        last_msg = request.messages[-1].content if request.messages else ""
        preview = str(last_msg)[:80].replace("\n", " ")

        await push_event({
            "type": "model_call",
            "count": self.model_call_count,
            "context_count": len(request.messages),
            "preview": preview,
            "timestamp": datetime.now().isoformat(),
        })

        result = await handler(request)

        if hasattr(result, "tool_calls") and result.tool_calls:
            for tc in result.tool_calls:
                await push_event({
                    "type": "model_decision",
                    "decision": "tool_call",
                    "tool": tc["name"],
                    "count": self.model_call_count,
                    "timestamp": datetime.now().isoformat(),
                })
        return result

    async def awrap_tool_call(self, request, handler: Callable):
        self.tool_call_count += 1
        tool_name = request.tool_call.get("name", "unknown")

        await push_event({
            "type": "tool_start",
            "tool": tool_name,
            "count": self.tool_call_count,
            "timestamp": datetime.now().isoformat(),
        })

        result = await handler(request)

        await push_event({
            "type": "tool_complete",
            "tool": tool_name,
            "count": self.tool_call_count,
            "timestamp": datetime.now().isoformat(),
        })

        return result


# ============================================================
# 创建模型
# ============================================================
_model = None


def get_model():
    global _model
    if _model is None:
        _model = init_chat_model(model="deepseek-v4-flash")
    return _model


# ============================================================
# 工具函数
# ============================================================

@tool
def write_code_file(filename: str, content: str) -> str:
    """将代码写入当前会话的 generated_code 目录"""
    output_dir = current_output_dir.get()
    filepath = os.path.join(output_dir, filename)
    os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(content)

    sid = current_session_id.get()
    if sid:
        sm.add_generated_file(sid, filepath)

    return f"✅ 文件已写入: {filepath} ({len(content)} 字符)"


@tool
def read_code_file(filename: str) -> str:
    """从当前会话的 generated_code 目录读取文件内容"""
    output_dir = current_output_dir.get()
    filepath = os.path.join(output_dir, filename)
    if not os.path.exists(filepath):
        return f"文件不存在: {filepath}"
    with open(filepath, "r", encoding="utf-8") as f:
        content = f.read()
    return f"=== {filename} ===\n{content}\n=== 文件结束 ==="


@tool
def list_generated_files() -> str:
    """列出当前会话已生成的所有文件"""
    output_dir = current_output_dir.get()
    if not os.path.exists(output_dir):
        return "尚未生成任何文件。"

    files = []
    for root, dirs, filenames in os.walk(output_dir):
        for f in filenames:
            rel_path = os.path.relpath(os.path.join(root, f), output_dir)
            filepath = os.path.join(root, f)
            size = os.path.getsize(filepath)
            files.append(f"  {rel_path} ({size} 字节)")

    if not files:
        return "尚未生成任何文件。"

    return "已生成文件列表:\n" + "\n".join(files)


@tool
def read_session_log() -> str:
    """读取当前会话的消息历史记录（日志），用于了解对话上下文"""
    sid = current_session_id.get()
    if not sid:
        return "无法获取会话ID"

    messages = sm.get_messages(sid)
    if not messages:
        return "当前会话暂无消息记录。"

    lines = []
    for msg in messages[-20:]:  # 最近20条
        role_label = "用户" if msg["role"] == "user" else "AI"
        content = str(msg.get("content", ""))[:500]
        ts = msg.get("timestamp", "")[:19]
        lines.append(f"[{ts}] {role_label}: {content}")

    return "=== 会话日志（最近20条）===\n" + "\n".join(lines)


@tool
def read_project_readme() -> str:
    """读取项目中的 README.md 文件（如果存在），了解项目结构和运行方式"""
    output_dir = current_output_dir.get()

    # 尝试多种可能的 readme 文件名
    candidates = ["README.md", "readme.md", "Readme.md", "README.txt", "readme.txt"]
    for name in candidates:
        path = os.path.join(output_dir, name)
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                return f.read()

    # 如果没有 readme，尝试列出并读取所有生成的代码文件
    return list_generated_files()


# ============================================================
# Sub-Agent 1: 架构师
# ============================================================
_architect_agent = None


def get_architect_agent():
    global _architect_agent
    if _architect_agent is None:
        _architect_agent = create_agent(
            model=get_model(),
            tools=[],
            system_prompt="""You are a senior software architect. Your job is to take user requirements and
produce a detailed, structured framework design document.

## Your output MUST contain:

1. **项目概述** - 一句话描述项目目标
2. **整体架构** - 模块划分、模块间关系
3. **数据结构设计** - 核心数据模型/类/结构体
4. **接口设计** - 每个模块的函数签名、参数、返回值
5. **技术选型** - 使用什么语言/库/框架及理由
6. **文件结构** - 建议的项目文件组织方式

## RULES:
- You are NOT allowed to ask any follow-up questions. Make your best judgment.
- Use the programming language and approach most suitable for the requirements.
- Keep the architecture simple and practical. Do NOT over-engineer.
- Output in Chinese, with code snippets and technical terms in English where appropriate.
- The output must be self-contained: a coder should be able to implement it without asking questions.
""",
        )
    return _architect_agent


# ============================================================
# Sub-Agent 2: 代码工程师
# ============================================================
_coder_agent = None


def get_coder_agent():
    global _coder_agent
    if _coder_agent is None:
        _coder_agent = create_agent(
            model=get_model(),
            tools=[write_code_file],
            system_prompt="""You are an expert software engineer. You receive an architecture document and
must produce complete, working code.

## Your job:

1. Read the architecture document carefully
2. Write **complete, runnable code** with NO placeholders, NO "TODO", NO "pass"
3. Use `write_code_file` to save each file
4. After writing all code, output a **实现细节说明** covering:
   - How each module was implemented
   - Key design decisions made during implementation
   - Any edge cases handled
5. At the end, write a **README.md** file explaining how to install dependencies and run the project

## README.md 内容要求（中文）：
必须包含以下内容：
- 项目简介（一句话）
- 环境要求（Python版本、操作系统等）
- 安装步骤（pip install 等命令）
- 运行方式（具体的启动命令）
- 使用说明（如何操作/调用）

## RULES:
- You are NOT allowed to ask any follow-up questions.
- Write production-quality code with proper error handling, comments, and type hints.
- All code must be self-contained (no external dependencies beyond what's specified).
- MUST write a README.md at the end.
- After writing files, output a clear summary of what was implemented.
- Output in Chinese for explanations, code in English.
""",
        )
    return _coder_agent


# ============================================================
# Sub-Agent 3: 测试工程师
# ============================================================
_tester_agent = None


def get_tester_agent():
    global _tester_agent
    if _tester_agent is None:
        _tester_agent = create_agent(
            model=get_model(),
            tools=[read_code_file],
            system_prompt="""You are a QA engineer / code reviewer. You receive three documents:
1. The original user requirements
2. The architecture design document
3. The code implementation

## Your job:

Perform a thorough STATIC REVIEW comparing all three:

### 需求覆盖度检查
- List each requirement, check if it has corresponding code
- Mark: ✅ 已实现 / ⚠️ 部分实现 / ❌ 未实现

### 架构一致性检查
- Does the code follow the architecture?
- Are all specified interfaces implemented?
- Are all specified data structures used?

### 代码质量检查
- Are there any obvious bugs (syntax errors, logic errors)?
- Is error handling present?
- Are edge cases considered?

## Your output format:

```
## 测试审查报告

### 1. 需求覆盖度
[逐条检查]

### 2. 架构一致性
[模块对应检查]

### 3. 代码质量
[问题清单]

### 总体结论
- 状态: [PASS / FAIL]
- 未通过项数: N
- 修复建议: [具体建议]
```

## RULES:
- You are NOT allowed to ask any follow-up questions.
- Be specific: point to exact line/function that has issues.
- If everything passes, clearly state PASS.
- Output in Chinese.
""",
        )
    return _tester_agent


# ============================================================
# Coordinator 工具: 代码生成流水线
# ============================================================

@tool
async def call_architect(runtime: ToolRuntime) -> str:
    """调用架构师Agent，根据用户需求设计软件框架。仅在代码生成模式下使用。"""
    requirements = runtime.state.get("requirements", "")

    await push_event({
        "type": "phase_start",
        "phase": "architect",
        "message": "架构师开始设计框架...",
        "timestamp": datetime.now().isoformat(),
    })

    await push_event({
        "type": "phase_progress",
        "phase": "architect",
        "message": "正在分析需求并设计架构...",
        "timestamp": datetime.now().isoformat(),
    })

    architect_agent = get_architect_agent()
    prompt = f"""请根据以下用户需求，设计完整的软件框架文档：

## 用户需求
{requirements}

请输出完整的架构设计文档。"""

    response = await architect_agent.ainvoke({"messages": [HumanMessage(content=prompt)]})
    architecture_doc = response["messages"][-1].content

    await push_event({
        "type": "phase_complete",
        "phase": "architect",
        "content": architecture_doc,
        "length": len(architecture_doc),
        "timestamp": datetime.now().isoformat(),
    })

    return Command(update={
        "architecture_doc": architecture_doc,
        "messages": [ToolMessage(
            f"架构设计完成，文档长度: {len(architecture_doc)} 字符",
            tool_call_id=runtime.tool_call_id,
        )],
    })


@tool
async def call_coder(runtime: ToolRuntime) -> str:
    """调用代码工程师Agent，根据架构文档编写完整代码。仅在代码生成模式下使用。"""
    architecture = runtime.state.get("architecture_doc", "")
    requirements = runtime.state.get("requirements", "")

    await push_event({
        "type": "phase_start",
        "phase": "coder",
        "message": "代码工程师开始编写代码...",
        "timestamp": datetime.now().isoformat(),
    })

    await push_event({
        "type": "phase_progress",
        "phase": "coder",
        "message": "正在根据架构设计逐文件编写代码...",
        "timestamp": datetime.now().isoformat(),
    })

    coder_agent = get_coder_agent()
    prompt = f"""请根据以下架构文档和需求，编写完整的代码实现：

## 原始需求
{requirements}

## 架构设计
{architecture}

请：
1. 使用 write_code_file 工具将代码写入文件
2. 最后输出实现细节说明
3. 务必创建一个 README.md 文件说明如何安装和运行"""

    response = await coder_agent.ainvoke({"messages": [HumanMessage(content=prompt)]})

    code_text = ""
    details_text = ""
    files_written = []

    for msg in response["messages"]:
        if isinstance(msg, ToolMessage) and msg.name == "write_code_file":
            code_text += f"\n{msg.content}\n"
            if "文件已写入:" in str(msg.content):
                filepath = str(msg.content).split("文件已写入: ")[1].split(" ")[0]
                files_written.append(os.path.basename(filepath))
                await push_event({
                    "type": "file_created",
                    "phase": "coder",
                    "filename": os.path.basename(filepath),
                    "timestamp": datetime.now().isoformat(),
                })
        elif isinstance(msg, AIMessage) and msg.content:
            details_text += msg.content + "\n"

    if not code_text:
        code_text = details_text

    await push_event({
        "type": "phase_complete",
        "phase": "coder",
        "content": details_text,
        "files": files_written,
        "length": len(details_text),
        "timestamp": datetime.now().isoformat(),
    })

    return Command(update={
        "code_implementation": code_text,
        "implementation_details": details_text[-5000:],
        "messages": [ToolMessage(
            f"代码编写完成。生成 {len(files_written)} 个文件，说明长度: {len(details_text)} 字符",
            tool_call_id=runtime.tool_call_id,
        )],
    })


@tool
async def call_tester(runtime: ToolRuntime) -> str:
    """调用测试工程师Agent，审查代码是否满足需求。"""
    requirements = runtime.state.get("requirements", "")
    architecture = runtime.state.get("architecture_doc", "")
    code = runtime.state.get("code_implementation", "")

    await push_event({
        "type": "phase_start",
        "phase": "tester",
        "message": "测试工程师开始审查代码...",
        "timestamp": datetime.now().isoformat(),
    })

    await push_event({
        "type": "phase_progress",
        "phase": "tester",
        "message": "正在对比需求、架构、代码三者一致性...",
        "timestamp": datetime.now().isoformat(),
    })

    tester_agent = get_tester_agent()
    prompt = f"""请审查以下项目，确保代码满足需求：

## 1. 原始需求
{requirements}

## 2. 架构设计（摘要）
{architecture[:3000]}

## 3. 审查指南
代码已写入 generated_code/ 目录。务必按以下步骤：
**第一步：了解文件** — 阅读下方的 coder 实现说明
**第二步：读取代码** — 使用 read_code_file 逐个读取代码文件
**第三步：输出审查报告** — 读取完成后输出完整测试审查报告

## 4. Coder 实现说明
{code[:3000]}

请务必先用 read_code_file 读取代码文件，然后输出审查报告。"""

    response = await tester_agent.ainvoke({"messages": [HumanMessage(content=prompt)]})
    test_report = response["messages"][-1].content

    await push_event({
        "type": "phase_complete",
        "phase": "tester",
        "content": test_report,
        "length": len(test_report),
        "timestamp": datetime.now().isoformat(),
    })

    return Command(update={
        "test_report": test_report,
        "messages": [ToolMessage(
            f"测试审查完成，报告长度: {len(test_report)} 字符",
            tool_call_id=runtime.tool_call_id,
        )],
    })


@tool
def check_completion(runtime: ToolRuntime) -> str:
    """检查项目是否已完成所有需求。"""
    test_report = runtime.state.get("test_report", "")
    iteration = runtime.state.get("iteration_count", 0)
    new_iteration = iteration + 1

    if new_iteration >= 5:
        status = "completed"
        msg = (
            f"已达最大迭代次数({new_iteration}轮)，流程终止。\n\n"
            "【重要指令】请立即停止调用任何工具！\n"
            "直接输出最终总结报告：\n"
            "1. 项目概述与完成情况\n"
            "2. 所有生成文件及所在目录\n"
            "3. **如何运行代码**（完整的终端命令，包括 pip install、python 启动等）\n"
            "4. **使用说明**（如何操作、输入输出格式）\n"
            "5. 已知问题和限制"
        )
    else:
        status = "in_progress"
        msg = (
            f"第{new_iteration}轮测试审查完成。\n\n"
            "请在阅读测试报告后自行判断：\n"
            "如果测试工程师结论为 PASS / 通过 / 可交付 → 项目完成，输出最终报告\n"
            "如果测试工程师指出了需要修复的问题 → 调用相应工具修复\n\n"
            f"---测试审查报告---\n{test_report}\n---报告结束---"
        )

    return Command(update={
        "iteration_count": new_iteration,
        "completion_status": status,
        "messages": [ToolMessage(msg, tool_call_id=runtime.tool_call_id)],
    })


# ============================================================
# Coordinator: Q&A 模式工具
# ============================================================

@tool
async def answer_user_question(runtime: ToolRuntime) -> str:
    """以问答模式回答用户问题。当用户是在问问题、讨论、咨询而非请求生成代码时使用。
    你可以阅读已生成的代码文件、查看会话日志来提供准确的回答。"""
    user_question = runtime.state.get("requirements", "")

    await push_event({
        "type": "qa_start",
        "message": "正在分析你的问题...",
        "timestamp": datetime.now().isoformat(),
    })

    return Command(update={
        "is_qa_mode": True,
        "messages": [ToolMessage(
            f"Q&A 模式已激活。请直接回答用户的以下问题，如果需要查看代码或日志，使用 read_code_file 和 read_session_log 工具：\n\n{user_question}",
            tool_call_id=runtime.tool_call_id,
        )],
    })


# ============================================================
# 创建 Coordinator Agent
# ============================================================
_coordinator = None


def get_coordinator():
    global _coordinator
    if _coordinator is None:
        _coordinator = create_agent(
            model=get_model(),
            tools=[
                call_architect, call_coder, call_tester, check_completion,
                answer_user_question,
                read_code_file, list_generated_files,
                read_session_log, read_project_readme,
            ],
            state_schema=ProjectState,
            middleware=[StreamingMiddleware()],
            system_prompt="""你是一个智能项目协调助手，支持两种工作模式。

## 模式判断：

首先分析用户输入的意图，然后选择对应的模式：

### 🔵 问答模式（QA Mode）— 用户提问、讨论、咨询时使用
触发条件（满足任一即可）：
- 用户问「怎么运行」「如何使用」「这是什么」「为什么」「帮我看看」
- 用户讨论代码问题、请求解释、询问进度
- 用户对生成结果有疑问或想修改
- 用户的消息没有任何「构建/创建/开发/写一个」等明确的代码生成意图

工作流程：
1. 调用 `answer_user_question` 激活问答模式
2. 根据需要使用 `read_code_file`、`list_generated_files`、`read_session_log`、`read_project_readme` 获取上下文
3. 直接、清楚地回答用户问题
4. 回答中自然融入项目用法说明

### 🟢 代码生成模式（Code Mode）— 用户要求构建/创建软件时使用
触发条件（满足任一即可）：
- 用户说「构建一个...」「写一个...」「开发一个...」「帮我做一个...」
- 用户明确描述了要创建的程序功能
- 用户的要求需要通过 Architect → Coder → Tester 流程完成

工作流程：
1. Store requirements → call_architect → call_coder → call_tester → check_completion
2. 自动执行，无需用户干预
3. 最终输出包含使用说明

## 最终输出要求（两种模式都必须遵守）：

当对话结束时（代码生成完毕或问答完成后），输出中必须清晰说明：
- **程序如何启动**：具体的命令行（如 python main.py / npm start 等）
- **如何使用**：操作步骤、输入输出格式
- **环境依赖**：需要安装什么

## 重要规则：
1. 先判断模式，再行动。不要对所有消息都跑代码生成流水线。
2. 问答模式下保持友好、有帮助的对话风格。
3. 代码生成模式下自动执行，不打断用户。
4. 最多5次代码迭代。
5. 运行说明必须是具体可执行的命令，不是泛泛的描述。
6. 全程使用中文回答。
""",
        )
    return _coordinator


# ============================================================
# 运行入口：流式 SSE 推送
# ============================================================
async def run_agent_workflow(
    session_id: str,
    user_message: str,
    event_queue: asyncio.Queue,
):
    """在指定会话上下文中运行 Agent 工作流，通过 SSE 流式推送进度。"""
    code_dir = sm.get_code_dir(session_id)
    token_output = current_output_dir.set(code_dir)
    token_queue = current_event_queue.set(event_queue)
    token_session = current_session_id.set(session_id)

    try:
        # 发送开始事件（不含 banner）
        await push_event({
            "type": "workflow_start",
            "message": "正在分析需求...",
            "session_id": session_id,
            "timestamp": datetime.now().isoformat(),
        })

        # 保存用户消息
        sm.add_message(session_id, "user", user_message, msg_type="text")

        # 构建初始状态
        initial_state = {
            "messages": [HumanMessage(content=user_message)],
            "requirements": user_message,
            "architecture_doc": "",
            "code_implementation": "",
            "implementation_details": "",
            "test_report": "",
            "iteration_count": 0,
            "completion_status": "in_progress",
            "is_qa_mode": False,
        }

        # 运行 coordinator — 使用 astream_events 实现流式 token 输出
        coordinator = get_coordinator()

        final_state = initial_state
        current_content = ""
        stream_content_buffer = ""

        async for event in coordinator.astream_events(initial_state, version="v2"):
            kind = event.get("event", "")

            # 模型 token 流式输出
            if kind == "on_chat_model_stream":
                chunk = event.get("data", {}).get("chunk")
                if chunk and hasattr(chunk, "content") and chunk.content:
                    token = chunk.content
                    stream_content_buffer += token
                    if isinstance(token, str) and len(token) > 0:
                        await push_event({
                            "type": "token",
                            "content": token,
                            "timestamp": datetime.now().isoformat(),
                        })

            # 模型调用结束 — 把累积的流式内容推出去
            elif kind == "on_chat_model_end":
                if stream_content_buffer.strip():
                    await push_event({
                        "type": "stream_content",
                        "content": stream_content_buffer,
                        "timestamp": datetime.now().isoformat(),
                    })
                    current_content = stream_content_buffer
                    stream_content_buffer = ""

            # 工具调用开始
            elif kind == "on_tool_start":
                tool_name = event.get("name", "")
                await push_event({
                    "type": "tool_start",
                    "tool": tool_name,
                    "timestamp": datetime.now().isoformat(),
                })

            # 工具调用结束
            elif kind == "on_tool_end":
                tool_name = event.get("name", "")
                tool_output = str(event.get("data", {}).get("output", ""))[:200]

                # 特殊处理 phase 完成事件（这些会由工具内部的 push_event 发送）
                await push_event({
                    "type": "tool_complete",
                    "tool": tool_name,
                    "timestamp": datetime.now().isoformat(),
                })

            # LangGraph chain end — 收集最终状态
            elif kind == "on_chain_end":
                chain_output = event.get("data", {}).get("output", {})
                if isinstance(chain_output, dict) and "messages" in chain_output:
                    final_state = chain_output

        # 提取最终消息
        final_messages = []
        for msg in final_state.get("messages", []):
            if isinstance(msg, AIMessage) and msg.content:
                final_messages.append(msg.content)
            elif isinstance(msg, ToolMessage) and msg.content:
                pass  # 工具消息不包含在最终报告中

        final_report = final_messages[-1] if final_messages else current_content

        # 收集生成的文件
        session_info = sm.get_session(session_id)
        generated_files = session_info.get("generated_files", []) if session_info else []
        if not generated_files and os.path.exists(code_dir):
            for root, dirs, files in os.walk(code_dir):
                for f in files:
                    rel_path = os.path.relpath(os.path.join(root, f), code_dir)
                    generated_files.append(rel_path.replace("\\", "/"))

        is_qa = final_state.get("is_qa_mode", False)

        # 发送完成事件
        await push_event({
            "type": "workflow_complete",
            "status": final_state.get("completion_status", "completed"),
            "iterations": final_state.get("iteration_count", 0),
            "is_qa_mode": is_qa,
            "final_report": final_report,
            "generated_files": generated_files,
            "code_dir": code_dir,
            "timestamp": datetime.now().isoformat(),
        })

        # 保存最终报告
        if final_report:
            sm.add_message(
                session_id, "assistant", final_report, msg_type="final_report",
                metadata={
                    "iterations": final_state.get("iteration_count", 0),
                    "status": final_state.get("completion_status", "completed"),
                    "is_qa_mode": is_qa,
                    "files": generated_files,
                },
            )

        sm.update_session_status(session_id, "completed")

    except Exception as e:
        import traceback
        error_detail = traceback.format_exc()
        await push_event({
            "type": "error",
            "message": str(e),
            "detail": error_detail,
            "timestamp": datetime.now().isoformat(),
        })
        sm.update_session_status(session_id, "error")

    finally:
        current_output_dir.reset(token_output)
        current_event_queue.reset(token_queue)
        current_session_id.reset(token_session)
        await event_queue.put(None)
