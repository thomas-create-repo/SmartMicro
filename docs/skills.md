# 内置 Skill

| 用途 | Skill |
| --- | --- |
| 制作与编辑 | `stage-design`、`pro-editing` |
| 页面设计与文档结构 | `slide-craft`、`slide-dsl`、`stage-dsl` |
| 讲授、实操与实验 | `lecture-style`、`workshop-style`、`deep-interactive` |
| 调研与事实核查 | `deep-research`、`fact-check` |
| 教学方法 | `feynman-learning`、`understanding-by-design`、`zone-of-proximal-development`、`learning-to-learn`、`social-emotional-learning`、`k12-core-literacy-planning` |

- 前端输入 `/` 可选择 Skill，Agent 也可按任务需要读取。
- 系统先提供名称和描述索引，正文及参考文件通过受限 `read_skill` 按需加载。
- 每轮固定资源快照，重载只影响后续运行，避免分页拼接不同版本。
- 正文读取默认 30,000 个 Unicode 字符，单次上限 50,000；通过 `nextOffset` 续读。
- 当前请求显式选择或实际开始读取的 Skill 成为加载依赖；正文的版本、连续覆盖、字节数及哈希通过校验后，才放行依赖的生成或写入。
- 完整性校验说明正文已进入有效模型上下文，不代表模型必然遵守所有教学要求。
- Skill 提供教学方法与制作规范，不执行 Bash 或其他脚本；内部生成提示词位于 `generators/`。

实现细节见 [agent-runtime/README.md](../agent-runtime/README.md) 与 [skill-migration/](skill-migration/)。
