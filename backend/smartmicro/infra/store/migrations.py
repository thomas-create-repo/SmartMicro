from .connection import now


class StoreMigrationsMixin:
    def migrate_multi_course(self):
        from backend.smartmicro.domain.shared.model import digest

        with self.transaction():
            if self.find("migration", "multi-course-v2"):
                return
            self.put("user", self.owner_id, {"id": self.owner_id, "deployment": "local-single-user"})
            for kind in ("stage", "session"):
                owner_kind = "course_owner" if kind == "stage" else "session_owner"
                for item in self.list(kind):
                    if not self.find(owner_kind, item["id"]):
                        owner = item.get("ownerId", self.owner_id)
                        self.put(
                            owner_kind,
                            item["id"],
                            {"ownerId": owner, "version": 2, "migrated": True, "deletedAt": item.get("deletedAt")},
                        )
            for stage in self.list("stage"):
                if stage.get("approvedPlan"):
                    self.put(
                        "course_approval",
                        stage["id"],
                        {"stageId": stage["id"], "planHash": digest(stage["approvedPlan"]), "version": 2},
                    )
            for session in self.list("session"):
                sid = session["id"]
                stage_id = session.get("stageId")
                session.update(
                    activeStageId=stage_id,
                    linkedStageIds=[stage_id] if stage_id else [],
                    metadataVersion=2,
                    unfinishedGoals={stage_id: {"goal": "full-course", "touchedSceneIds": [], "touchedSlotIds": []}}
                    if stage_id and session.get("fullCourseGoal")
                    else {},
                )
                session.pop("fullCourseGoal", None)
                question = session.get("pendingQuestion")
                if question:
                    question = {
                        **question,
                        "stageId": stage_id,
                        "expectedRevision": (self.find("stage", stage_id) or {}).get("revision") if stage_id else None,
                    }
                    session["pendingQuestion"] = question
                    self.put("question", question["id"], question)
                    if question["kind"] == "plan_approval":
                        self.put(
                            "plan_approval",
                            question["id"],
                            {
                                "approvalId": question["id"],
                                "sessionId": sid,
                                "kind": "update" if stage_id else "create",
                                "stageId": stage_id,
                                "plan": question["plan"],
                                "planHash": digest(question["plan"]),
                                "planVersion": question["planVersion"],
                                "expectedRevision": question["expectedRevision"],
                                "state": "pending",
                                "createdStageId": None,
                                "version": 2,
                            },
                        )
                if session.get("approvedPlan"):
                    aid = "legacy:" + sid
                    self.put(
                        "plan_approval",
                        aid,
                        {
                            "approvalId": aid,
                            "sessionId": sid,
                            "kind": "create",
                            "stageId": None,
                            "plan": session["approvedPlan"],
                            "planHash": digest(session["approvedPlan"]),
                            "planVersion": session.get("planVersion", 0),
                            "state": "created" if stage_id else "approved",
                            "createdStageId": stage_id,
                            "version": 2,
                            "legacy": True,
                        },
                    )
                self.put("session", sid, session)
            for run in self.list("run"):
                if "courseTargets" in run:
                    continue
                session = self.find("session", run["sessionId"]) or {}
                stage_id = session.get("stageId")
                run["courseTargets"] = (
                    {
                        stage_id: {
                            "stageId": stage_id,
                            "goal": run.get("goal", "local"),
                            "touchedSceneIds": run.get("touchedSceneIds", []),
                            "touchedSlotIds": run.get("touchedSlotIds", []),
                        }
                    }
                    if stage_id
                    else {}
                )
                run["metadataVersion"] = 2
                self.put("run", run["id"], run)
            self.put("migration", "multi-course-v2", {"version": 2, "createdAt": now()})

    def migrate_run_targets(self):
        with self.transaction():
            if self.find("migration", "multi-course-run-targets-v2"):
                return
            for run in self.list("run"):
                if "courseTargets" in run:
                    continue
                session = self.find("session", run["sessionId"]) or {}
                stage_id = session.get("stageId")
                run["courseTargets"] = (
                    {
                        stage_id: {
                            "stageId": stage_id,
                            "goal": run.get("goal", "local"),
                            "touchedSceneIds": run.get("touchedSceneIds", []),
                            "touchedSlotIds": run.get("touchedSlotIds", []),
                        }
                    }
                    if stage_id
                    else {}
                )
                run["metadataVersion"] = 2
                self.put("run", run["id"], run)
            self.put("migration", "multi-course-run-targets-v2", {"version": 2, "createdAt": now()})
