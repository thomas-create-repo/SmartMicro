# ClassroomAgent · 在线课堂 Agent

通过自然语言制作、修改和学习可交互的数字课程。课程页面、教学动作与配音分别生成和保存，支持 AI 教师讲解、三位虚拟同学参与圆桌讨论、数值实验和基础测验。

**Pi Agent SDK** 驱动课程制作，**LangGraph** 调度课堂互动，**FastAPI + React** 提供工作台与播放器。

## 核心能力

| 能力 | 说明 |
| --- | --- |
| 自然语言制作 | 先确认课程方案，再逐页生成页面、讲稿、教学动作与配音 |
| 多课程编辑 | 同一对话可查询和编辑多门课程，写入前核对课程、页面和版本 |
| 教师讲解 | 按保存的动作播放语音，配合聚光、激光和实验参数操作 |
| 圆桌讨论 | 教师与三位虚拟同学按上下文接话，调度器决定等待或结束 |
| 实验与测验 | 数值参数模拟、预设与重置；单选测验、判题和解析 |
| 质量检查 | 浏览器程序检查、真实截图观察、媒体状态与检查指纹 |
| 持久化恢复 | SQLite、SDK Session、LangGraph Checkpoint 与事件历史 |

## 快速开始

### 1. 环境要求

- Python **3.12+**
- Node.js **22.x**（实测 22.13.1 可用；启动 Agent 时会自动加 `--experimental-strip-types`）
- [uv](https://docs.astral.sh/uv/) 与 npm
- 一个[硅基流动](https://cloud.siliconflow.cn/) API Key（真实生成和配音会产生费用）

### 2. 安装依赖

```sh
UV_CACHE_DIR="$PWD/.uv-cache" uv sync --locked
npm ci --ignore-scripts --cache "$PWD/data/npm-cache"
PLAYWRIGHT_BROWSERS_PATH="$PWD/data/browsers" .venv/bin/python -m playwright install chromium
cp .env.example .env
```

所有命令都在仓库根目录执行。`node_modules/`、`.venv/`、`data/` 都是生成目录，不进 Git；删掉后重跑上面的命令即可恢复。

### 3. 配置

编辑 `.env`，最少只需要填一个 Key：

```sh
SILICONFLOW_API_KEY=sk-...
```

其余有默认值，一般不用改：

| 配置 | 默认值 |
| --- | --- |
| `SILICONFLOW_BASE_URL` | `https://api.siliconflow.cn/v1` |
| `SILICONFLOW_CHAT_MODEL` | `Qwen/Qwen3-VL-32B-Thinking` |
| `SILICONFLOW_IMAGE_MODEL` | `Qwen/Qwen-Image` |
| `SILICONFLOW_TTS_MODEL` / `_VOICE` | `FunAudioLLM/CosyVoice2-0.5B` / `anna` |
| `TAVILY_API_KEY` | 空（可选，未配置时联网搜索不可用） |

对话模型必须同时支持图片输入和原生 `tool_calls`；实测 `Qwen3-VL-32B-Instruct` 会把工具调用输出成 `<tool_call>` 文本，所以默认用 Thinking 版本。

### 4. 启动

首次启动或改过前端后构建一次：

```sh
npm run build
```

日常启动：

```sh
npm start
```

打开 **http://127.0.0.1:8001/** 或 **http://localhost:8001/**。后端同时提供 API 和构建后的前端，不需要单独启动前端。

启动后可查 `GET /api/capabilities`，`creation`、`image`、`tts` 都应为 `true`；为 `false` 时按返回的 `missing` 字段补齐配置。

### 5. 前端开发模式

两个终端：

```sh
npm start      # 后端 8001
npm run dev    # Vite 5173，/api 代理到后端
```

打开 Vite 打印的地址。页面检查与截图仍读取已构建的 `frontend/dist`。

## 使用示例

制作课程，在对话框输入：

> /workshop-style 为初中生制作一节光的折射实验课，包含概念说明、可调入射角的实验和三道单选题。

Agent 先给出课程方案，确认后逐页生成，最后做程序检查和截图检查。常用流程：

```text
ask_user 确认方案 → create_stage → generate_scene → generate_actions
→ generate_tts → check_scene(program) → render_scene_preview
→ check_scene(visual) → list_scenes 核对状态
```

修改课程直接用自然语言描述，例如「把第二页标题改成光为什么会转弯」「只改第三页讲稿并重新配音」。版本不一致时服务端会拒绝写入，要求重新读取。

进入课堂后可以文字提问，讨论点选择参与或跳过；播放位置、答题和对话分别持久化。

## 架构

```mermaid
flowchart TD
    UI[React 工作台] --> API[FastAPI]
    API --> PI[Pi Agent SDK 制作 Session]
    PI --> TOOLS[Python 课程工具]
    PI --> SKILLS[Skill 索引与资源]
    TOOLS --> GEN[页面 / 动作 / 图片 / 配音]
    TOOLS --> CHECK[Playwright 检查与截图]
    TOOLS --> DB[SQLite]
    API --> EVENTS[事件与 SSE]
    EVENTS --> UI
    PLAYER[课堂播放器] --> GRAPH[LangGraph 课堂]
    GRAPH --> ACTOR[教师或一位虚拟同学]
    ACTOR --> ACK[浏览器执行回执]
    ACK --> GRAPH
```

制作与课堂是两条独立链路：Pi SDK 负责自主制作与工具调用，LangGraph 负责课堂实时互动。

## 更多文档

- 文档索引：[docs/README.md](docs/README.md)
- 课堂运行时与验收记录：[docs/classroom-runtime.md](docs/classroom-runtime.md)、[docs/task-free-runtime-acceptance.md](docs/task-free-runtime-acceptance.md)
- Pi SDK 桥接与 Skill 加载：[agent-runtime/README.md](agent-runtime/README.md)

## 开发命令

```sh
npm run build                              # 前端构建 + 类型检查
.venv/bin/python -m backend.export_contracts  # 重新生成 contracts/
.venv/bin/python -m unittest discover -s tests  # Python 测试
```

## 许可

见 [LICENSE](LICENSE) 与 [ATTRIBUTION.md](ATTRIBUTION.md)。
