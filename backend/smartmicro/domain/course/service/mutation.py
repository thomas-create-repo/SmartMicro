"""Course document mutation and rename, separated from patch/edit routing."""

import copy
from collections.abc import Callable

from backend.smartmicro.domain.course.models import Stage, scene_fingerprint
from backend.smartmicro.domain.shared.errors import fail
from backend.smartmicro.domain.shared.model import digest
from backend.smartmicro.infra.store import now


class CourseMutationMixin:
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


__all__ = ["CourseMutationMixin"]
