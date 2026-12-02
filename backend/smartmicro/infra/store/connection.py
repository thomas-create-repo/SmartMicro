import copy
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from backend.smartmicro.domain.session.timeline import project
from backend.smartmicro.domain.shared.model import uid
from backend.smartmicro.domain.shared.scope import Scope


def now() -> str:
    return datetime.now(UTC).isoformat()


class StoreConnectionMixin:
    def __init__(self, path: Path, scope: Scope | None = None):
        self.scope = scope or Scope.local()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.transaction_lock = threading.RLock()
        self.db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA busy_timeout=5000")
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version not in (0, 1):
            raise RuntimeError("数据库版本不兼容；请按 README 恢复对应备份")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS records (
                kind TEXT NOT NULL, id TEXT NOT NULL, body TEXT NOT NULL,
                updated TEXT NOT NULL, PRIMARY KEY(kind,id));
            CREATE TABLE IF NOT EXISTS events (
                seq INTEGER PRIMARY KEY AUTOINCREMENT, session TEXT NOT NULL,
                kind TEXT NOT NULL, body TEXT NOT NULL, created TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS events_session ON events(session,seq);
            CREATE TABLE IF NOT EXISTS calls (
                run TEXT NOT NULL, request TEXT NOT NULL, body TEXT,
                PRIMARY KEY(run,request));
            CREATE TABLE IF NOT EXISTS timeline (
                session TEXT NOT NULL, id TEXT NOT NULL, first_seq INTEGER NOT NULL,
                last_seq INTEGER NOT NULL, body TEXT NOT NULL, PRIMARY KEY(session,id));
            CREATE INDEX IF NOT EXISTS timeline_order ON timeline(session,first_seq);
            PRAGMA user_version=1;
        """)
        if not self.find("migration", "timeline-v1"):
            with self.transaction():
                for row in self.db.execute("SELECT seq,session,kind,body,created FROM events ORDER BY seq").fetchall():
                    project(
                        self,
                        {
                            "seq": row[0],
                            "sessionId": row[1],
                            "kind": row[2],
                            "data": json.loads(row[3]),
                            "createdAt": row[4],
                        },
                    )
                # Older chat-only sessions are retained with an explicit legacy marker.
                for chat in self.list("chat"):
                    sid = chat["sessionId"]
                    if not self.db.execute(
                        'SELECT 1 FROM timeline WHERE session=? AND json_extract(body,"$.kind")=? LIMIT 1',
                        (sid, chat["role"]),
                    ).fetchone():
                        self.event(
                            sid,
                            "user_message" if chat["role"] == "user" else "text_delta",
                            {"text": chat["text"], "messageId": chat["id"], "segmentId": chat["id"], "legacy": True},
                            source="legacy",
                            version=1,
                        )
                self.put("migration", "timeline-v1", {"version": 2})

        self.migrate_multi_course()
        self.migrate_run_targets()

    @property
    def owner_id(self) -> str:
        return self.scope.owner_id

    @property
    def tenant_id(self) -> str:
        return self.scope.tenant_id

    def remove_media(self, media_id: str, directory: Path):
        """Maintenance deletion refuses pinned classroom and current course media.

        There is no automatic GC. Use this method for future cleanup instead of
        deleting files directly; old classroom references remain pinned.
        """
        from backend.smartmicro.domain.shared.errors import fail

        with self.transaction():
            record = self.get("media", media_id)
            if record.get("ownerId", self.owner_id) != self.owner_id:
                fail("ACCESS_OWNER", "不能清理其他用户的媒体")
            pinned = any(r["mediaId"] == media_id for r in self.list("learning_media"))
            for stage in self.list("stage"):
                for scene in stage.get("scenes", []):
                    pinned = pinned or any(a.get("audioId") == media_id for a in scene.get("actions", []))
                    pinned = pinned or any(
                        e.get("mediaId") == media_id for e in scene.get("content", {}).get("elements", [])
                    )
            if pinned:
                fail("MEDIA_REFERENCED", "媒体仍被课程或保留的课堂引用，不能清理")
            path = (directory / record["file"]).resolve()
            if path.parent != directory.resolve():
                fail("MEDIA_PATH", "媒体路径越界")
            path.unlink(missing_ok=True)
            self.db.execute("DELETE FROM records WHERE kind='media' AND id=?", (media_id,))

    def owned(self, kind, id):
        item = self.find(kind, id)
        if not item or item.get("deletedAt"):
            return False
        owner = self.find("course_owner" if kind == "stage" else kind + "_owner", id)
        return bool(owner and owner.get("ownerId") == self.owner_id and not owner.get("deletedAt"))

    def require_session(self, sid):
        from backend.smartmicro.domain.shared.errors import fail

        if not self.owned("session", sid):
            fail("ACCESS_OWNER", "对话不存在或不属于当前本地用户")
        return self.get("session", sid)

    def link_course(self, sid, stage_id, active=False):
        if not self.owned("stage", stage_id):
            from backend.smartmicro.domain.shared.errors import fail

            fail("ACCESS_OWNER", "课程不属于当前本地用户")
        session = self.require_session(sid)
        linked = list(session.get("linkedStageIds", []))
        if stage_id not in linked:
            linked.append(stage_id)
        changes = {"linkedStageIds": linked}
        if active:
            changes.update(activeStageId=stage_id, stageId=stage_id)
        self.put("course_link", sid + ":" + stage_id, {"sessionId": sid, "stageId": stage_id, "updatedAt": now()})
        return self.patch_session(sid, **changes)

    @contextmanager
    def transaction(self):
        with self.transaction_lock:
            if self.db.in_transaction:
                yield
                return
            self.db.execute("BEGIN IMMEDIATE")
            try:
                yield
                self.db.execute("COMMIT")
            except BaseException:
                self.db.execute("ROLLBACK")
                raise

    def get(self, kind: str, id: str) -> dict:
        row = self.db.execute("SELECT body FROM records WHERE kind=? AND id=?", (kind, id)).fetchone()
        if not row:
            raise KeyError(f"{kind} 不存在")
        return json.loads(row[0])

    def find(self, kind: str, id: str) -> dict | None:
        try:
            return self.get(kind, id)
        except KeyError:
            return None

    def put(self, kind: str, id: str, body: dict) -> dict:
        self.db.execute(
            "INSERT INTO records VALUES (?,?,?,?) ON CONFLICT(kind,id) DO UPDATE SET body=excluded.body,updated=excluded.updated",
            (kind, id, json.dumps(body, ensure_ascii=False, allow_nan=False), now()),
        )
        return copy.deepcopy(body)

    def list(self, kind: str) -> list[dict]:
        return [
            json.loads(row[0])
            for row in self.db.execute("SELECT body FROM records WHERE kind=? ORDER BY updated DESC", (kind,))
        ]

    def delete(self, kind: str, id: str) -> None:
        self.db.execute("DELETE FROM records WHERE kind=? AND id=?", (kind, id))

    def delete_where(self, kind: str, **matches: Any) -> None:
        sql = "DELETE FROM records WHERE kind=?"
        params: list[Any] = [kind]
        for field, value in matches.items():
            if value is None:
                continue
            sql += f" AND json_extract(body,'$.{field}')=?"
            params.append(value)
        self.db.execute(sql, params)

    def session(self, stage_id: str | None = None) -> dict:
        if stage_id and not self.owned("stage", stage_id):
            from backend.smartmicro.domain.shared.errors import fail

            fail("ACCESS_OWNER", "不能关联无归属课程")
        body = {
            "id": uid("session"),
            "stageId": stage_id,
            "state": "idle",
            "runId": None,
            "pendingQuestion": None,
            "approvedPlan": None,
            "planVersion": 0,
            "piSessionFile": None,
            "createdAt": now(),
            "sources": [],
            "activeStageId": stage_id,
            "linkedStageIds": [stage_id] if stage_id else [],
            "metadataVersion": 4,
        }
        with self.transaction():
            self.put("session_owner", body["id"], {"ownerId": self.owner_id, "version": 2})
            self.put("session", body["id"], body)
            if stage_id:
                self.link_course(body["id"], stage_id, active=True)
        return body

    def patch_session(self, id: str, **changes: Any) -> dict:
        body = self.get("session", id)
        body.update(changes)
        return self.put("session", id, body)

    def close(self) -> None:
        self.db.close()
