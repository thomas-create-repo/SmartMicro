import json

from backend.smartmicro.domain.session.timeline import project

from .connection import now


class StoreEventsMixin:
    def event(self, session: str, kind: str, body: dict, *, source="workbench", version=2, captured_at=None) -> dict:
        with self.transaction():
            created = now()
            run = body.get("runId") or (self.find("session", session) or {}).get("runId")
            body = {
                **body,
                "runId": run,
                "_eventVersion": version,
                "_source": source,
                "_capturedAt": captured_at or created,
            }
            cur = self.db.execute(
                "INSERT INTO events(session,kind,body,created) VALUES(?,?,?,?)",
                (session, kind, json.dumps(body, ensure_ascii=False, allow_nan=False), created),
            )
            event = {
                "version": version,
                "source": source,
                "eventType": kind,
                "payload": body,
                "capturedAt": captured_at or created,
                "sessionId": session,
                "runId": run,
                "seq": cur.lastrowid,
                "kind": kind,
                "data": body,
                "createdAt": created,
            }
            event["timeline"] = project(self, event)
            self.put("event_projection", str(event["seq"]), {"nodeIds": [n["id"] for n in event["timeline"]]})
            return event

    def capture_tool(self, event, parameters=None, result=None):
        body = event["data"]
        key = event["sessionId"] + ":" + str(event["runId"]) + ":" + body["toolCallId"]
        prior = self.find("pi_tool_detail", key) or {
            "parameters": None,
            "result": None,
            "parametersComplete": False,
            "source": "pi",
            "version": 2,
        }
        # One frozen SDK final result. Late updates cannot replace the receipt.
        if prior["result"] is not None:
            return
        if parameters is not None:
            prior.update(parameters=parameters, parametersComplete=True)
        if result is not None:
            prior["result"] = result
        self.put("pi_tool_detail", key, prior)

    def pi_event(self, session, run, message):
        key = run + ":" + str(message["seq"])
        with self.transaction():
            if self.find("pi_receipt", key):
                return
            payload = message["payload"]
            from backend.smartmicro.agent.tools.result import safe

            # Image input was delivered to the SDK/model. UI reads the durable media attachment.
            if payload.get("result"):
                payload = json.loads(json.dumps(payload))
                details = payload["result"].get("details") or {}
                media_id = (details.get("data") or {}).get("mediaId") if isinstance(details.get("data"), dict) else None
                for block in payload["result"].get("content", []):
                    if block.get("type") == "image":
                        block.pop("data", None)
                        block["url"] = "/api/media/" + media_id if media_id else None
            event = self.event(
                session,
                payload["eventType"],
                safe({**payload, "runId": run}),
                source="pi",
                captured_at=message["capturedAt"],
            )
            tool_call_id = payload.get("toolCallId")
            if tool_call_id:
                operation = self.find("operation_record", run + ":" + tool_call_id)
                if operation:
                    operation.setdefault("sdkEvents", {})[payload["eventType"]] = event["seq"]
                    self.put("operation_record", operation["id"], operation)
            self.put("pi_receipt", key, {"seq": event["seq"]})
            return event

    def timeline(self, session, before=None, limit=50):
        maximum = self.db.execute("SELECT COALESCE(MAX(seq),0) FROM events WHERE session=?", (session,)).fetchone()[0]
        entries = self.db.execute(
            "SELECT body FROM timeline WHERE session=? AND first_seq<? ORDER BY first_seq DESC LIMIT ?",
            (session, before if before is not None else maximum + 1, max(1, min(limit, 100)) + 1),
        ).fetchall()
        more = len(entries) > limit
        nodes = [json.loads(row[0]) for row in entries[:limit]][::-1]
        for node in nodes:
            node.setdefault("source", "legacy")
        return {
            "nodes": nodes,
            "snapshotSeq": maximum,
            "before": nodes[0]["firstSeq"] if more and nodes else None,
            "version": 2,
        }

    def events(self, session: str, after: int = 0, limit: int = 500) -> "list[dict]":
        entries = [
            {
                "version": json.loads(row[2]).get("_eventVersion", 1),
                "source": json.loads(row[2]).get("_source", "legacy"),
                "eventType": row[1],
                "payload": json.loads(row[2]),
                "capturedAt": json.loads(row[2]).get("_capturedAt", row[3]),
                "sessionId": session,
                "runId": json.loads(row[2]).get("runId"),
                "seq": row[0],
                "kind": row[1],
                "data": json.loads(row[2]),
                "createdAt": row[3],
                "timeline": [],
            }
            for row in self.db.execute(
                "SELECT seq,kind,body,created FROM events WHERE session=? AND seq>? ORDER BY seq LIMIT ?",
                (session, after, limit),
            )
        ]
        # Send each current node once per batch. Avoid persisting/retransmitting
        # a full accumulated assistant message for every token event.
        last = {}
        for event in entries:
            projection = self.find("event_projection", str(event["seq"])) or {}
            for node_id in projection.get("nodeIds", []):
                last[node_id] = event
            if projection.get("timeline"):
                event["timeline"] = projection["timeline"]
        for node_id, event in last.items():
            row = self.db.execute("SELECT body FROM timeline WHERE session=? AND id=?", (session, node_id)).fetchone()
            if row:
                node = json.loads(row[0])
                node.setdefault("source", "legacy")
                event["timeline"].append(node)
        return entries

    def cached_call(self, run: str, request: str) -> dict | None:
        row = self.db.execute("SELECT body FROM calls WHERE run=? AND request=?", (run, request)).fetchone()
        return json.loads(row[0]) if row and row[0] else None

    def cache_call(self, run: str, request: str, body: dict) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO calls VALUES(?,?,?)", (run, request, json.dumps(body, ensure_ascii=False))
        )
