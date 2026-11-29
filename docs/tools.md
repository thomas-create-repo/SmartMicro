# 课程制作工具

以下分组用于说明能力，不是代码中的工具权限分类。完整参数契约位于 [backend/tool_args.py](../backend/tool_args.py) 和 [contracts/schema.json](../contracts/schema.json)。

| 能力 | 工具 |
| --- | --- |
| 用户决策 | `ask_user` |
| 制作规范与资料 | `read_skill`、`web_search`、`fetch_url` |
| 课程查询 | `list_stages`、`read_stage`、`grep_stage`、`list_scenes` |
| 创建与编辑 | `create_stage`、`rename_stage`、`edit_deck`、`patch_stage` |
| 内容与素材生成 | `generate_scene`、`generate_actions`、`generate_image` |
| 教师声音与配音 | `list_voices`、`set_teacher_voice`、`generate_tts` |
| 预览与检查 | `render_scene_preview`、`check_scene` |

## 三个编辑接口的分工

- `rename_stage`：课程名称及描述。
- `edit_deck`：页面插入、删除、排序、标题、brief 和来源绑定。
- `patch_stage`：单个已有页面的内容与教学动作；另保留独立主题补丁，不能与页面操作混用。

## 写入与幂等

写入在服务端校验归属、真实目标、版本、占用和实际影响范围。操作记录保存请求参数哈希；同一请求的已完成结果可重放，参数变化拒绝，未知付费结果不会自动重新请求。
