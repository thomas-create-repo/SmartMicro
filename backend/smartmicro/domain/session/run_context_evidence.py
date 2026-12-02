"""Verified read evidence and operation target selection."""

import copy
import re

from backend.smartmicro.domain.shared.errors import fail
from backend.smartmicro.infra.store import now

from .run_context_shared import issue_key


class RunContextEvidenceMixin:
    def ensure(self, sid, run_id):
        self.store.require_session(sid)
        run = self.store.get("run", run_id)
        if run.get("sessionId") != sid:
            fail("RUN_SCOPE", "运行不属于当前对话")
        context = run.get("runContext")
        if context:
            if context["sessionId"] != sid or context["ownerId"] != self.store.owner_id:
                fail("ACCESS_OWNER", "运行上下文不属于当前用户")
            return copy.deepcopy(context)
        context = {
            "sessionId": sid,
            "runId": run_id,
            "ownerId": self.store.owner_id,
            "sourceMessageId": run.get("sourceMessageId"),
            "courses": {},
            "createdAt": now(),
        }
        self.store.put("run", run_id, {**run, "runContext": context})
        return context

    def save(self, context):
        run = self.store.get("run", context["runId"])
        self.store.put("run", context["runId"], {**run, "runContext": context})

    def verified(self, sid, run_id, stage, pages, *, whole=False):
        context = self.ensure(sid, run_id)
        prior = context["courses"].get(stage.id, {})
        # Old page evidence cannot be carried across a revision changed outside this run.
        same = prior.get("confirmedRevision") == stage.revision
        entry = {
            **prior,
            "stageId": stage.id,
            "title": stage.title,
            "confirmedRevision": stage.revision,
            "verifiedPageIds": sorted(set(pages) | set(prior.get("verifiedPageIds", []) if same else [])),
            "wholeRead": whole or bool(same and prior.get("wholeRead")),
            "verifiedAt": now(),
        }
        entry.setdefault("baselineIssueKeys", [issue_key(i) for i in self.courses.summary(stage)["issues"]])
        entry.setdefault("targetPageIds", [])
        entry.setdefault("operated", False)
        entry.setdefault("fullCourse", False)
        context["courses"][stage.id] = entry
        self.save(context)

    def observe(self, sid, run_id, name, args, data):
        stage_id = getattr(args, "stageId", None)
        if not stage_id or name not in {"read_stage", "list_scenes", "grep_stage"}:
            return
        stage = self.courses.stage(stage_id)
        whole = False
        pages = set()
        if name == "list_scenes":
            pages = {p.id for p in stage.approvedPlan.pages}
            whole = True
        elif name == "grep_stage":
            scene_ids = {m.get("sceneId") for m in data["matches"]}
            pages = {s.planPageId for s in stage.scenes if s.id in scene_ids}
        elif args.sceneId:
            pages = {s.planPageId for s in stage.scenes if s.id == args.sceneId}
        elif not args.path:
            # A truncated whole-course read is not proof of receiving all page IDs.
            whole = data["offset"] == 0 and not data["hasMore"]
            if whole:
                pages = {p.id for p in stage.approvedPlan.pages}
        else:
            match = re.match(r"^/scenes/(\d+)(?:/|$)", args.path)
            if match and int(match[1]) < len(stage.scenes):
                pages = {stage.scenes[int(match[1])].planPageId}
        self.verified(sid, run_id, stage, pages, whole=whole)

    def approval(self, sid, run_id, stage_id, approval_id):
        approval = self.store.get("plan_approval", approval_id)
        if approval.get("sessionId") != sid or approval.get("approvedRunId") != run_id:
            return  # Historical approval is a prerequisite, not a new full-course request.
        stage = self.courses.stage(stage_id)
        self.verified(sid, run_id, stage, {p.id for p in stage.approvedPlan.pages}, whole=True)
        context = self.ensure(sid, run_id)
        context["courses"][stage_id].update(fullCourse=True, approvalId=approval_id, operated=True)
        self.save(context)


__all__ = ["RunContextEvidenceMixin"]
