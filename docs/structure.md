# 目录结构与当前范围

## 目录结构

```text
ClassroomAgent/
├── backend/          Python API、课程工具、课堂图与持久化
├── agent-runtime/    Pi SDK 桥接、事件、Skill 发现与加载校验
├── frontend/         React 工作台、播放器、实验桥与课堂对话
├── contracts/        共享 JSON Schema 与 TypeScript 类型
├── generators/       按页面类型加载的生成提示词
├── skills/           内置 SKILL.md 与按需参考资源
├── scripts/          维护及独立验收脚本
├── tests/            Python 合同测试与 Node 检查
├── docs/             架构、迁移说明及历史验收摘要
├── .env.example      无密钥的配置样例
├── pyproject.toml    Python 项目定义
├── uv.lock           Python 依赖锁
├── package.json      Node 依赖与运行命令
└── package-lock.json Node 依赖锁
```

运行时自动建立 `data/`，保存 SQLite、媒体、日志、Pi Session 和课堂 Checkpoint。运行数据、`.env`、依赖目录与构建产物不进入仓库。迁移已有课程时需要另行备份和恢复 `data/`。

## 当前范围

- 本地单用户应用，默认只监听 `127.0.0.1`；没有公网多人身份认证与租户隔离的完整部署方案。
- 页面支持普通 slide、数值模拟 interactive 与基础单选 quiz。
- 课堂固定一位教师与三位 AI 同学，同学只发言。
- 不提供 PPTX 导入导出、任意代码执行、3D/game 引擎或个人 Skill 创建工具。
- 模型、搜索、图片和语音需要外部服务；并非离线应用。
