import copy
from collections.abc import Callable

import jsonpatch
import jsonpointer

from backend.smartmicro.domain.course.models import (
    Stage,
    program_fingerprint,
    scene_fingerprint,
    visual_fingerprint,
)
from backend.smartmicro.domain.course.patch_result import patch_result
from backend.smartmicro.domain.shared.errors import DomainError, fail  # noqa: F401
from backend.smartmicro.domain.shared.model import digest
from backend.smartmicro.infra.config import settings
from backend.smartmicro.infra.store import now


class CourseEditingMixin:
    def mutate(
        self,
        session_id,
        stage_id,
        revision,
        change: Callable,
        *,
        bind_audio=False,
        repair_run=None,
        actor="agent",
        operation_id=None,
    ):
        with self.lock(stage_id):
            old = self.scope(session_id, stage_id, actor == "agent")
            if actor == "user":
                self.user_authorize(session_id, stage_id, operation_id)
            if old.revision != revision:
                fail("REVISION_CONFLICT", f"预期版本 {revision}，实际 {old.revision}；重新读取后再修改")
            doc = copy.deepcopy(old.model_dump())
            change(doc)
            doc["approvedPlan"]["title"] = doc["title"]
            for scene in doc["scenes"]:
                page = next((p for p in doc["approvedPlan"]["pages"] if p["id"] == scene["planPageId"]), None)
                if page:
                    page["title"] = scene["title"]
            candidate = Stage.model_validate(doc)
            if not bind_audio:
                self.normalize_audio(candidate, old)
            self.validate_media(candidate)
            if actor == "agent":
                from backend.smartmicro.domain.session.run_context import active_operation

                context = active_operation.get()
                if context:
                    context["manager"].validate_change(context, old, candidate)
            candidate.revision = old.revision + 1
            candidate.updatedAt = now()
            candidate.status = "draft"
            candidate.outstanding = []
            with self.store.transaction():
                if repair_run:
                    for previous in old.scenes:
                        target = next((s for s in candidate.scenes if s.planPageId == previous.planPageId), None)
                        if target and scene_fingerprint(old, previous) != scene_fingerprint(candidate, target):
                            self.repair(repair_run, stage_id, previous.planPageId, consume=True)
                self.store.put("stage", stage_id, candidate.model_dump())
                self.store.put(
                    "course_approval",
                    stage_id,
                    {"stageId": stage_id, "planHash": digest(candidate.approvedPlan.model_dump()), "version": 2},
                )
                self.store.link_course(session_id, stage_id)
                self.store.event(
                    session_id,
                    "course_updated",
                    {
                        "stageId": stage_id,
                        "title": candidate.title,
                        "description": candidate.description,
                        "revision": candidate.revision,
                        "sceneCount": len(candidate.scenes),
                        "actor": actor,
                    },
                )
            return self.view(stage_id)

    def rename(self, session_id, args):
        before = self.scope(session_id, args.stageId, True)

        def change(doc):
            doc["title"] = args.title
            if args.description is not None:
                doc["description"] = args.description

        saved = self.mutate(session_id, args.stageId, args.expectedRevision, change)
        after = Stage.model_validate(saved)
        return {
            "stageId": after.id,
            "revision": after.revision,
            "title": after.title,
            "description": after.description,
            "changes": self.changes(before, after),
            "readback": {"tool": "read_stage", "stageId": after.id, "detail": "tree"},
        }

    def edit_speech(self, session_id, stage_id, scene_id, action_id, args):
        self.scope(session_id, stage_id)
        key = session_id + ":" + args.requestId
        request_hash = digest({"stageId": stage_id, "sceneId": scene_id, "actionId": action_id, **args.model_dump()})
        with self.lock(stage_id), self.store.transaction():
            prior = self.store.find("speech_request", key)
            if prior:
                if prior["requestHash"] != request_hash:
                    fail("REQUEST_CONFLICT", "同一请求标识不能用于不同讲稿内容")
                return prior["result"]
            self.acquire_operation(session_id, stage_id, args.requestId, "speech_edit")

            def change(doc):
                action = next(
                    (a for s in doc["scenes"] if s["id"] == scene_id for a in s["actions"] if a["id"] == action_id),
                    None,
                )
                if not action or action["type"] != "speech":
                    fail("SPEECH_NOT_FOUND", "目标必须是当前页面已有的 speech 动作")
                action["text"] = args.text

            result = self.mutate(
                session_id, stage_id, args.expectedRevision, change, actor="user", operation_id=args.requestId
            )
            self.store.put("speech_request", key, {"requestHash": request_hash, "result": result})
            self.store.event(
                session_id,
                "user_operation",
                {
                    "operationId": args.requestId,
                    "operation": "speech_edit",
                    "status": "completed",
                    "stageId": stage_id,
                    "sceneId": scene_id,
                    "actionId": action_id,
                    "revision": result["revision"],
                    "label": "保存讲稿",
                },
            )
            self.release_operation(session_id, args.requestId)
            return result

    def patch(self, session_id, args, repair_run=None):
        operations = [op.model_dump() if hasattr(op, "model_dump") else copy.deepcopy(op) for op in args.operations]
        from backend.smartmicro.agent.tools.documents import target_path

        before = self.scope(session_id, args.stageId, True)
        if before.revision != args.expectedRevision:
            fail("REVISION_CONFLICT", "请重新读取当前版本")
        branches = set()
        page_indexes = set()
        for op in operations:
            op["_relativePath"] = op["path"]
            op["path"] = target_path(before.model_dump(), op.get("target"), op["path"])
        for operation in operations:
            path = operation.get("path", "")
            if not isinstance(path, str):
                fail("PATCH_ARGUMENT", "修改路径必须为 JSON Pointer 字符串")
            parts = path.split("/")
            if path in ("/title", "/description"):
                fail("COURSE_METADATA_USE_RENAME_STAGE", "课程名称和描述请使用 rename_stage")
            if (
                len(parts) >= 4
                and parts[1] == "scenes"
                and parts[2].isdigit()
                and parts[3] in {"title", "brief", "sourceIds"}
            ):
                fail("PAGE_METADATA_USE_EDIT_DECK", "页面标题、brief 和来源关联请使用 edit_deck")
            if path == "/theme" or path.startswith("/theme/"):
                branches.add("theme")
            elif len(parts) >= 4 and parts[1] == "scenes" and parts[2].isdigit() and parts[3] in {"content", "actions"}:
                index = int(parts[2])
                if index >= len(before.scenes):
                    fail("SCENE_NOT_FOUND", "页面不存在")
                branches.add("page")
                page_indexes.add(index)
            else:
                fail(
                    "PATCH_SCOPE", "patch_stage 只接受单页 content/actions 或独立课程 theme；目录及元数据请使用对应工具"
                )
            if operation.get("op") not in {"add", "remove", "replace", "test", "replace_text"}:
                fail("PATCH_SCOPE", "不支持的补丁操作")
            if operation["op"] == "replace_text":
                if not isinstance(operation.get("old"), str) or not operation["old"]:
                    fail("PATCH_ARGUMENT", "replace_text 必须显式提供非空字符串 old")
                if not isinstance(operation.get("new"), str):
                    fail("PATCH_ARGUMENT", "replace_text 必须显式提供字符串 new；删除内容请传空字符串")
        if len(branches) > 1:
            fail("PATCH_SCOPE", "课程 theme 与页面补丁必须分开调用")
        if len(page_indexes) > 1:
            fail("PATCH_SCOPE", "一次 patch_stage 只能修改一个已有页面")

        def change(doc):
            for op in operations:
                if op.get("target"):
                    target = op.pop("target")
                    op["path"] = target_path(doc, target, op["_relativePath"])
                if op["op"] == "replace" and isinstance(op.get("value"), dict):
                    existing = jsonpointer.resolve_pointer(doc, op["path"])
                    if isinstance(existing, dict) and "id" in existing and op["value"].get("id") != existing["id"]:
                        fail("PATCH_IDENTITY", "替换已有实体必须保留 ID")
                if op["op"] == "replace_text":
                    value = jsonpointer.resolve_pointer(doc, op["path"])
                    old = op.get("old", "")
                    if not isinstance(value, str) or not old or value.count(old) != 1:
                        fail("ANCHOR_AMBIGUOUS", "字符串替换要求原锚点恰好出现一次")
                    jsonpointer.set_pointer(doc, op["path"], value.replace(old, op["new"], 1))
                else:
                    jsonpatch.JsonPatch([{k: v for k, v in op.items() if not k.startswith("_")}]).apply(
                        doc, in_place=True
                    )
            # Existing entity identities are immutable; additions must have unique IDs.
            for operation in operations:
                parts = operation["path"].split("/")
                if operation["op"] != "test" and any(
                    k in parts for k in ("id", "planPageId", "audioId", "audioSignature", "audioStatus", "duration")
                ):
                    fail("PATCH_SYSTEM_FIELD", "禁止伪造身份或音频系统字段")
            for old_scene in before.scenes:
                new_scene = next((v for v in doc["scenes"] if v["planPageId"] == old_scene.planPageId), None)
                if not new_scene or new_scene["id"] != old_scene.id:
                    fail("PATCH_IDENTITY", "禁止改写页面身份")

        with self.lock(args.stageId):
            before = self.scope(session_id, args.stageId, True)
            saved = self.mutate(session_id, args.stageId, args.expectedRevision, change, repair_run=repair_run)
            self.store.link_course(session_id, args.stageId)
            return {
                **patch_result(before, saved, operations),
                "changes": self.changes(before, self.stage(args.stageId)),
            }

    def edit(self, session_id, args):
        before = self.scope(session_id, args.stageId, True)
        page_id = getattr(args, "pageId", None) or (args.page.id if args.operation == "insert" else None)
        page_before = next((p for p in before.approvedPlan.pages if p.id == page_id), None)
        scene_before = next((s for s in before.scenes if s.planPageId == page_id), None)

        def change(doc):
            pages = doc["approvedPlan"]["pages"]
            if args.operation == "insert":
                if not args.page or args.page.id in [p["id"] for p in pages] or args.index > len(pages):
                    fail("INVALID_PAGE", "插入页或位置无效")
                pages.insert(args.index, args.page.model_dump())
            elif args.operation == "reorder":
                if len(args.order) != len(pages) or set(args.order) != {p["id"] for p in pages}:
                    fail("INVALID_ORDER", "重排必须包含所有页面且每项恰好一次")
                doc["approvedPlan"]["pages"] = sorted(pages, key=lambda p: args.order.index(p["id"]))
            else:
                page = next((p for p in pages if p["id"] == args.pageId), None)
                if not page:
                    fail("PAGE_NOT_FOUND", "目录页不存在")
                if args.operation == "delete":
                    pages.remove(page)
                    doc["scenes"] = [s for s in doc["scenes"] if s["planPageId"] != args.pageId]
                elif args.operation == "rename":
                    if not args.title:
                        fail("TITLE_REQUIRED", "新标题不能为空")
                    page["title"] = args.title
                    for scene in doc["scenes"]:
                        if scene["planPageId"] == args.pageId:
                            scene["title"] = args.title
                elif args.operation == "set_brief":
                    page["brief"] = args.brief
                    for scene in doc["scenes"]:
                        if scene["planPageId"] == args.pageId:
                            scene["brief"] = args.brief
                elif args.operation == "set_sources":
                    scene = next((s for s in doc["scenes"] if s["planPageId"] == args.pageId), None)
                    if not scene:
                        fail("PAGE_NOT_GENERATED", "来源关联只能设置在已生成页面；先生成页面后再关联来源")
                    available = {source.id: source for source in before.sources}
                    for source_id in args.sourceIds:
                        source = available.get(source_id)
                        if not source:
                            fail("SOURCE_MISSING", "来源不属于目标课程")
                        access = (
                            self.store.find("source_access", session_id + ":" + args.stageId + ":" + source_id) or {}
                        )
                        if not access:
                            fail("SOURCE_NOT_READ", "请先在当前对话中读取该课程来源，再设置页面关联")
                        if access.get("sourceVersion") != source.sourceVersion:
                            fail("SOURCE_VERSION_CONFLICT", "来源版本已变化，请重新读取后设置关联")
                    scene["sourceIds"] = list(args.sourceIds)
            order = [p["id"] for p in doc["approvedPlan"]["pages"]]
            doc["scenes"].sort(key=lambda s: order.index(s["planPageId"]))

        saved = self.mutate(session_id, args.stageId, args.expectedRevision, change)
        self.store.link_course(session_id, args.stageId)
        after = Stage.model_validate(saved)
        affected = [p for p in after.approvedPlan.pages if p.id == page_id]
        affected_scene = next((s for s in after.scenes if s.planPageId == page_id), None)
        generated_content_stale = bool(
            scene_before
            and (
                args.operation == "set_brief"
                and page_before.brief != args.brief
                or args.operation == "set_sources"
                and scene_before.sourceIds != args.sourceIds
            )
        )
        result = {
            "stageId": after.id,
            "revision": after.revision,
            "operation": args.operation,
            "generatedContentStale": generated_content_stale,
            "changes": self.changes(before, after),
            "readback": {"tool": "read_stage", "stageId": after.id, "detail": "tree"},
        }
        if page_id:
            result.update(
                slotId=page_id,
                pageId=page_id,
                sceneId=affected_scene.id if affected_scene else None,
                affectedPage=(
                    {
                        "pageId": page_id,
                        "sceneId": affected_scene.id if affected_scene else None,
                        "title": affected_scene.title if affected_scene else affected[0].title,
                        "type": affected_scene.type if affected_scene else affected[0].type,
                        "brief": affected[0].brief if affected else page_before.brief,
                        "sourceIds": affected_scene.sourceIds if affected_scene else [],
                    }
                    if affected or page_before
                    else None
                ),
            )
        if args.operation == "delete":
            result["displacedSceneId"] = scene_before.id if scene_before else None
        if args.operation == "reorder":
            result["order"] = [p.id for p in after.approvedPlan.pages]
        return result

    def repair(self, run_id, stage_id, page_id, *, consume=False):
        key = ":".join((run_id, stage_id, page_id))
        record = self.store.find("repair", key) or {"count": 0}
        if record["count"] >= settings.max_repair_rounds:
            fail("REPAIR_BUDGET", "本轮此页修正次数已耗尽；保留问题，向用户报告或询问")
        if consume:
            record["count"] += 1
            self.store.put("repair", key, record)

    def generation_attempt(self, run_id, stage_id, page_id, kind):
        # Failed first generations have no scene ID: use the stable approved slot.
        key = ":".join((run_id, stage_id, page_id, kind))
        with self.store.transaction():
            record = self.store.find("generation_attempt", key) or {"count": 0}
            limit = 1 + settings.max_repair_rounds
            if record["count"] >= limit:
                fail("GENERATION_BUDGET", f"本轮此页 {kind} 生成已尝试 {limit} 次；保留成果，报告原因后停止重试")
            record["count"] += 1
            self.store.put("generation_attempt", key, record)

    def changes(self, before, after):
        changed = [s.id for s in before.scenes if not any(v.id == s.id for v in after.scenes)]
        audio = []
        invalid = []
        for scene in after.scenes:
            old = next((s for s in before.scenes if s.id == scene.id), None)
            if not old or old.model_dump() != scene.model_dump() or before.theme != after.theme:
                changed.append(scene.id)
            for mode, fn in (("visual", visual_fingerprint), ("program", program_fingerprint)):
                if old and fn(before, old, self.store) != fn(after, scene, self.store):
                    invalid.append({"sceneId": scene.id, "mode": mode})
            for a in scene.actions:
                previous = next((v for v in old.actions if v.id == a.id), None) if old else None
                if previous and previous.audioId and a.audioId != previous.audioId:
                    audio.append(a.id)
        return {
            "stageId": after.id,
            "sceneIds": changed,
            "audioInvalidated": audio,
            "audioInvalidatedCount": len(audio),
            "checksInvalidated": invalid,
        }
