# Agent Platform — 智能编程助手

基于 LangChain + LangGraph 的多 Agent 协作编程平台，支持**代码自动生成**和**智能问答**双模式。

> 架构师设计框架 → 代码工程师逐文件编码 → 测试工程师审查 → 迭代直至交付

## 功能特性

- **双模式切换**：自动判断用户意图，代码生成走三阶段流水线，提问讨论走 Q&A 模式
- **流式输出**：Token 级实时推送，像 ChatGPT 一样逐字显示 AI 的回答过程
- **多 Agent 协作**：Architect（架构师）、Coder（代码工程师）、Tester（测试工程师）分工协作
- **会话隔离**：每次对话独立目录 + 独立代码空间，互不干扰
- **一键启动**：提供 Windows exe 启动器，双击即用

## 技术架构

```
用户输入 → Coordinator（主控 Agent）
              ├─ 🔵 Q&A 模式：直接回答 + 可读取日志/代码上下文
              └─ 🟢 代码生成模式：
                   ├─ call_architect  → 架构师设计框架文档
                   ├─ call_coder      → 代码工程师编写完整代码
                   ├─ call_tester     → 测试工程师审查报告
                   └─ check_completion → 迭代判断（最多 5 轮）
```

- **模型**：DeepSeek V4 Flash（via LangChain `init_chat_model`）
- **前端**：原生 HTML/CSS/JS，SSE 流式事件驱动
- **后端**：FastAPI + Uvicorn，异步事件队列 + SSE 推送
- **状态管理**：LangGraph InMemorySaver + `contextvars` 多会话并发隔离
- **持久化**：SQLite 元数据 + JSONL 消息存储 + 文件系统代码目录

## 快速开始

### 环境要求

- Python 3.10+
- DeepSeek API Key（设置环境变量 `DEEPSEEK_API_KEY`）

### 安装

```bash
cd agent-platform
pip install -r requirements.txt
```

### 配置

在项目根目录创建 `.env` 文件：

```env
DEEPSEEK_API_KEY=你的DeepSeek_API_Key
```

### 启动

**方式一：直接运行 Python**

```bash
python main.py
```

服务启动后会自动打开浏览器访问 `http://127.0.0.1:8080`。

**方式二：双击 exe（Windows）**

直接双击 `启动全自动代码助手.exe`，无需手动打开终端。

### 使用说明

打开 `http://127.0.0.1:8080` 后：

1. 左侧自动创建新会话，或点击「+ 新对话」手动创建
2. 在底部输入框中输入你的需求或问题：

| 输入示例 | 模式 | 预期行为 |
|---|---|---|
| 「构建一个命令行待办事项管理器」 | 🟢 代码生成 | Architect → Coder → Tester 流水线，输出完整的可运行代码 |
| 「Python 多线程怎么用？」 | 🔵 问答 | 直接回答，必要时读取已有代码上下文 |
| 「帮我看看刚才生成的代码有什么问题」 | 🔵 问答 | 读取生成的文件，给出分析意见 |

3. 代码生成完成后，生成的文件保存在 `sessions/<会话ID>/generated_code/` 下，可以直接运行

### 重新构建 exe

如果修改了 `launcher.py` 或 venv 环境有变化：

```bash
build.bat
# 选 1：快速构建（只打包启动器，~8MB，30 秒）
# 选 2：完整构建（打包整个应用，~500MB，15 分钟）
```

## 项目结构

```
agent-platform/
├── main.py             # 启动入口（自动打开浏览器 + 启动服务）
├── server.py           # FastAPI 服务器（REST API + SSE 流式推送）
├── agent_runner.py     # Agent 核心逻辑（Coordinator + 3 子 Agent + 流式）
├── session_manager.py  # 会话管理（SQLite + JSONL + 文件系统隔离）
├── launcher.py         # exe 启动器源码
├── launcher.spec       # PyInstaller 打包配置
├── requirements.txt    # Python 依赖
├── 启动.bat            # Windows 批处理启动脚本
├── build.bat           # exe 构建脚本
├── 启动全自动代码助手.exe  # 编译好的 Windows 启动器
├── static/
│   └── index.html      # Web 前端界面
├── sessions/           # 会话数据（每个会话一个子目录，.gitignore 中排除）
└── sessions.db         # 会话元数据库（.gitignore 中排除）
```

## API 端点

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/sessions` | 列出所有会话 |
| POST | `/api/sessions` | 创建新会话 |
| GET | `/api/sessions/{id}` | 获取会话详情 |
| DELETE | `/api/sessions/{id}` | 删除会话 |
| PATCH | `/api/sessions/{id}` | 更新会话标题 |
| GET | `/api/sessions/{id}/messages` | 获取会话消息 |
| POST | `/api/sessions/{id}/execute` | 执行 Agent（SSE 流式返回） |

## License

MIT
