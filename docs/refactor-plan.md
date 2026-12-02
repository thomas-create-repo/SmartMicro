# 重构执行方案

> 目标：解决当前结构问题，为未来多租户留缝，不重写行为。
> 基线：Python `130 tests OK`，Node `13 tests pass`（2026-12-01）。

## 执行进度

- [x] Phase 0 卫生与护栏：格式化、ruff/prettier、边界测试、文件长度检查、备份。
- [x] Phase 1 网关拆包：`gateway/main.py`、`container.py`、routers、middleware、schemas。
- [x] Phase 2 领域搬包：`smartmicro/domain`、`agent`、`infra`；Python 源文件已全部低于硬上限。
- [x] Phase 4 前端拆目录：`app`、`components`、`core`、`styles`、`typings`，统一 `@/` 别名。
- [~] Phase 3 Repository 与租户缝：`Scope` 已贯穿 container/store/service；Timeline/Event/LearningEvent/Dialogue repository 已落地，SQL 已限制在 `infra/store`；通用 records 仍由 Store 提供。
- [x] Phase 5 契约与 CI 质量门：契约生成校验与 GitHub Actions 已接入。
- [x] 前端大组件与 CSS 已全部低于预算；`Classroom`/`Player` 控制器已抽成 `core/classroom/` hooks，视图组件只负责渲染。

## 一、四条规则怎么落地

| 规则 | 落地方式 |
| --- | --- |
| 代码非必要不要太长 | 单文件软上限 250 行、硬上限 400 行；函数 ≤ 50 行；`scripts/check_size.py` 进 CI；生成文件/测试/数据白名单 |
| 只能网关导入 agent，反之不行 | 物理分层 `backend/gateway/` 与 `backend/smartmicro/`；`tests/test_architecture_boundary.py` 用 AST 扫描，CI 失败即禁止合并 |
| 不要遗留单个模块 | 领域按 `course / classroom / session / narration` 建包；`backend/` 根目录最后只留 `__init__.py`、`__main__.py`、`gateway/`、`smartmicro/` |
| 未来多租户 | 现在只加 `Scope(owner_id)` 显式传参和 repository 过滤；不实现认证、不改数据库 schema |

依赖方向阶梯，逐阶段收紧：

```text
gateway  ->  services  ->  domain
                 |           ^
                 v           |
               infra --------+
                 ^
                 |
               agent
```

- `gateway` 只允许 import `services`、`domain`（类型）。
- `gateway` 不允许 import `infra`、`agent`，不允许出现 SQL。
- `domain` 不 import 任何外层，不 import FastAPI / SQLite / httpx。
- `services` 可以 import `domain`、`infra`、`agent`。
- `infra` 可以 import `domain`。
- 任何 `smartmicro` 代码都不能 import `backend.gateway` 或 `fastapi` / `starlette`。

## 二、目标结构

```text
backend/
├── gateway/                      # HTTP 网关层
│   ├── main.py                   # create_app()
│   ├── container.py              # AppContainer，lifespan 创建/关闭
│   ├── deps.py                   # FastAPI Depends
│   ├── middleware/
│   │   ├── origin.py
│   │   └── errors.py
│   ├── routers/
│   │   ├── system.py             # capabilities / voices / skills / media
│   │   ├── sessions.py           # session / message / run / timeline / SSE
│   │   ├── courses.py            # course / scene / speech / tts / quiz / inspection
│   │   └── classrooms.py         # classroom / command / progress / dialogue / SSE
│   └── schemas/                  # HTTP 请求/响应 DTO
│
├── smartmicro/                   # Agent/领域层，不 import fastapi
│   ├── domain/
│   │   ├── shared/               # Model, uid, digest, now, DomainError
│   │   ├── course/               # Stage/Scene/Plan/审批/版本/补丁
│   │   ├── classroom/            # 课堂模型、规则、运行时
│   │   ├── session/              # 会话、运行、时间线
│   │   └── narration/            # 讲稿、配音任务
│   ├── services/                 # 用例编排：CourseService / ClassroomService ...
│   ├── agent/
│   │   ├── pi/                   # spawn agent-runtime、协议、事件
│   │   ├── skills/               # Skill 索引与快照
│   │   └── tools/                # 工具契约、注册表、结果摘要
│   └── infra/
│       ├── store/                # SQLite + repositories
│       ├── providers/            # LLM / TTS / 图片 / 网页抓取
│       ├── media/                # 媒体文件
│       ├── inspection/           # Playwright 检查与截图
│       └── config.py
│
├── __init__.py
└── __main__.py
```

前端：

```text
frontend/src/
├── app/                          # App 入口、Provider、全局装配
├── components/
│   ├── ui/                       # Icon、ToolCard 等通用件
│   ├── workspace/                # WorkspaceShell、ChatTimeline、CoursePane...
│   └── classroom/                # Classroom、Player、DialogueHistory...
├── core/
│   ├── api.ts
│   ├── audio.ts
│   ├── storage.ts
│   ├── contracts.ts
│   ├── workbench/                # useWorkbench、事件归并、pendingMessage
│   ├── course/                   # useCourse
│   └── classroom/                # useClassroom
├── hooks/
├── styles/
└── types.ts
```

## 三、阶段与 PR 切片

### Phase 0 · 卫生与护栏（0.5 天）

- 备份 `data/`；打 git tag `pre-refactor`。
- 删除根目录残留的 `app/main.py`；从 `pyproject.toml` 移除 `fastapi-cdn-host`。
- 加 `ruff`、`prettier`、`eslint`、`.editorconfig`、`scripts/check_size.py`。
- 加 `tests/test_architecture_boundary.py`，先只启用「`smartmicro` 不得 import `gateway`/`fastapi`」。
- 跑一遍 130 + 13 个测试，确认仍是绿的。

### Phase 1 · 网关拆包（2–3 天）

- 新建 `backend/gateway/`：
  - `container.py` 显式构造 `Store / Services / Providers`，不再在 import 时 new 全局对象。
  - `deps.py` 从 `request.app.state` 取容器。
  - `middleware/` 收走 origin 校验、异常映射、路径预检。
  - `routers/` 按 system / sessions / courses / classrooms 拆掉 `backend/app.py` 的 38 条路由。
  - `schemas/` 收走目前写在 `app.py` 里的 `NewSession`、`Attempt`、`ActiveCourse`。
- `backend/app.py` 删除；`backend/__main__.py` 改用 `uvicorn.run(..., factory=True)` 启动 `create_app`。
- 验收：路由路径和 payload 不变；应用可创建两次；测试全绿；SSE 手测一遍。

### Phase 2 · 领域搬包（4–6 天，分 4 个 PR）

按依赖从底往上搬，每个 PR 只做 move + import 更新：

1. **shared + course**：`DomainError/fail` 先独立到 `domain/shared/errors.py`（当前 14 个模块从 `courses` 拿它，这是最划算的一刀）；`models.py` 按 course/classroom/session 拆；`courses.py` 拆成 `service / approvals / versioning / patches`。
2. **classroom**：`classroom_models.py` → `domain/classroom/models.py`；`classroom_model.py` → `agent/classroom/llm.py`；`classroom_runtime.py` 拆成 `runtime.py / graph.py / nodes.py / prompts.py`；`classrooms.py`、`classroom_dialogues.py`、`classroom_prompts.py`、`classroom_tools.py` 归位。
3. **session + narration**：`runtime.py` 拆成 `agent/pi/runner.py` 和 `domain/session/service.py`；`timeline.py`、`run_context.py`、`operations.py`、`legacy_tasks.py` 归 `domain/session/`；`narration.py` 归 `domain/narration/`。
4. **agent + infra**：`skills.py` → `agent/skills/`；`tools.py`、`tool_args.py`、`tool_result.py`、`tool_summary.py`、`document_tools.py` → `agent/tools/`；`store.py` → `infra/store/`；`providers.py` 663 行拆成 `llm/tts/image/web`；`config.py` 拆成小节；`inspection.py` → `infra/inspection/`。

每个 PR 验收：`unittest` 全绿 + Node 全绿 + 路由快照不变。格式化单独提交，不和搬文件混在一起。

### Phase 3 · Repository 与租户缝（2–3 天）

- 路由层禁止 SQL：`classroom_tool_details`、`list_sessions`、`tool_details` 里的原生 SQL 全部收进 repository。
- 新增 `SessionRepository / CourseRepository / ClassroomRepository / EventRepository / MediaRepository`，`Store` 只保留连接、事务、建表。
- 引入 `Scope(owner_id)`，由 gateway 的依赖注入传给 service/repository。现在默认 `local`，不实现认证。
- 未来多租户只需加 `tenant_id` 到 `Scope` 和记录，不用改调用方。

### Phase 4 · 前端拆目录（2–3 天）

- 平铺的 28 个文件按上面的 `app / components / core / hooks / styles` 归位。
- `App.tsx` 只保留装配；会话/课程/事件/localStorage/音频逻辑拆到 `core/workbench/`、`core/course/`、`core/classroom/`。
- 不改 UI、不改 API 契约。

### Phase 5 · 契约与质量门（1 天）

- `contracts/generated.ts` 只能由 `python -m backend.smartmicro...export_contracts` 生成，CI 检查是否过期。
- CI 增加：`ruff check`、`ruff format --check`、`prettier --check`、`tsc --noEmit`、`unittest`、`node --test`、architecture boundary、file size。
- 补 5 条 API 黄金用例：建课 → 改讲稿 → 版本冲突 → 进课堂 → 答题/跳过。

## 四、文件长度硬约束

- Python：软 250 行，硬 400 行；单函数软 40 行，硬 60 行。
- TS/TSX：软 200 行，硬 500/550 行；复杂交互控制器允许 550 行，视图必须拆到独立文件。
- CSS：硬 600 行，超出时按 `@import` 顺序拆分。
- 白名单：`contracts/generated.ts`、`contracts/schema.json`、测试、数据文件、生成产物。
- `scripts/check_size.py` 在 CI 失败时直接指出文件和行数。

当前状态：所有源文件已低于硬上限；`backend/app.py` 兼容层已删除；工具执行、课程 mutation、narration、课堂/播放器控制器已拆分。剩余最大 Python 文件约 332 行，前端控制器 431/446 行，`agent-runtime/main.ts` 429 行。

## 五、明确不做

- 不重写课堂 LangGraph，不重写前端 UI。
- 不引入 ORM、不换数据库、不做数据迁移。
- 不拆微服务，不引入 uv workspace（现在 7k 行不值得）。
- 不实现认证/租户隔离，只留 `Scope` 缝。
- 不把格式化和搬文件混在同一个 PR。

## 六、先做哪三个 PR

1. **PR-01 卫生**：删 `app/main.py`、加 ruff/prettier/eslint、边界测试骨架、备份与基线。
2. **PR-02 解耦错误类型**：`DomainError/fail` 独立，打断 `courses` 的中心依赖；不搬其他文件。
3. **PR-03 网关拆包**：`create_app` + `AppContainer` + 4 个 router + middleware，删除 `backend/app.py`。

PR-03 完成后，`app.py` 上帝文件、import 副作用、网关/agent 边界三个问题同时消失。后面都是按领域搬包，不会再出现「一次改几十个文件」的大爆炸。