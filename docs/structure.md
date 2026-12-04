# 目录结构与当前范围

## 目录结构

```text
SmartMicro/
├── backend/
│   ├── gateway/              # 网关层：FastAPI、routers、middleware、HTTP schemas
│   │   ├── main.py           # create_app()
│   │   ├── container.py      # AppContainer：显式构造服务
│   │   ├── deps.py
│   │   ├── middleware/
│   │   ├── routers/
│   │   └── schemas/
│   ├── smartmicro/           # Agent/领域层：不得 import gateway 或 fastapi
│   │   ├── domain/           # course / classroom / session / narration / shared / video
│   │   ├── agent/            # pi / skills / tools / contracts
│   │   └── infra/            # store / providers / inspection / blob / config
│   └── __main__.py
├── agent-runtime/            # Pi SDK 桥接（Node/TypeScript）
├── deploy/                   # compose.yml + ffmpeg video-worker 镜像
├── frontend/
│   └── src/
│       ├── app/              # App、入口、Preview 页面
│       ├── components/       # ui / workspace / classroom
│       ├── core/             # api、audio、bridge、contracts、classroom/、workbench/
│       ├── styles/
│       └── typings/
├── contracts/                # 共享 JSON Schema 与生成的 TypeScript 类型
├── generators/               # 按页面类型加载的生成提示词
├── skills/                   # 内置 SKILL.md 与按需参考资源
├── scripts/                  # 维护及独立验收脚本
├── tests/                    # Python 合同测试、架构边界测试与 Node 检查
├── docs/                     # 架构、迁移说明及验收摘要
├── pyproject.toml
├── ruff.toml
├── prettier.config.mjs
└── package.json
```

运行时自动建立 `data/`，保存 SQLite、媒体、日志、Pi Session 和课堂 Checkpoint。运行数据、`.env`、依赖目录与构建产物不进入仓库。

## 分层规则

- `gateway` 可以 import `smartmicro`。
- `smartmicro` 不能 import `gateway`、`fastapi` 或 `starlette`。
- 该规则由 `tests/test_architecture_boundary.py` 用 AST 扫描，违反时测试失败。
- HTTP 请求/响应模型放 `gateway/schemas/`；领域模型放 `smartmicro/domain/`。
- 文件长度由 `scripts/check_size.py` 检查：Python 400、TS 500、TSX 550、CSS 600，测试与生成文件白名单。
- 原生 SQL 只允许出现在 `smartmicro/infra/store/`；`tests/test_architecture_boundary.py` 会扫描 domain 和 gateway。
- `smartmicro/domain/shared/scope.py` 定义 `Scope(owner_id, tenant_id)`；`AppContainer` 接收 Scope，默认 `Scope.local()`，并传给 `Courses`、`SessionService`、`MediaService`、`Classrooms` 和 `Store`。
- 多租户尚未实现；后续只需把 tenant 过滤落到 repository，不恢复全局当前用户。
- `subprocess` 只允许出现在 `smartmicro/infra/video/`（以及 `deploy/video-worker`）；`boto3` 只允许出现在 `smartmicro/infra/blob/` 与 `smartmicro/infra/video/`。
- 微视频导出方案见 `docs/video-export.md`，决策记录在 `decisions/002-video-export.md`。

## 当前范围

- 本地单用户应用，默认只监听 `127.0.0.1`；没有公网多人身份认证与租户隔离的完整部署方案。
- 页面支持普通 slide、数值模拟 interactive 与基础单选 quiz。
- 课堂固定一位教师与三位 AI 同学，同学只发言。
- 不提供 PPTX 导入导出、任意代码执行、3D/game 引擎或个人 Skill 创建工具。
- 模型、搜索、图片和语音需要外部服务；并非离线应用。