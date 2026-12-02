from __future__ import annotations

import json
from datetime import datetime


def project_legacy(store, event):
    sid, kind, body, seq = event["sessionId"], event["kind"], event["data"], event["seq"]
    context = store.find("timeline_context", sid) or {"runId": None, "messageId": None, "segmentId": None}
    run = body.get("runId") or context["runId"]
    if kind == "run_started":
        context.update(runId=run, messageId=None, segmentId=None)
    mid = body.get("messageId") or context["messageId"] or run
    segment = body.get("segmentId") or context["segmentId"]
    changed = []

    def node(key, category, updates, status="completed", append=False):
        prior = store.db.execute("SELECT body FROM timeline WHERE session=? AND id=?", (sid, key)).fetchone()
        value = (
            json.loads(prior[0])
            if prior
            else {
                "id": key,
                "sessionId": sid,
                "runId": run,
                "messageId": mid,
                "segmentId": segment,
                "toolCallId": body.get("requestId"),
                "kind": category,
                "firstSeq": seq,
                "createdAt": event["createdAt"],
                "data": {"detailsAvailable": False} if category == "tool" else {},
            }
        )
        if append:
            updates = {**updates, "text": value["data"].get("text", "") + updates.get("text", "")}
        value["data"].update(updates)
        value.update(lastSeq=seq, updatedAt=event["createdAt"], status=status)
        if category == "tool" and status not in ("running", "streaming"):
            value["data"]["durationMs"] = max(
                0,
                round(
                    (
                        datetime.fromisoformat(event["createdAt"]) - datetime.fromisoformat(value["createdAt"])
                    ).total_seconds()
                    * 1000
                ),
            )
        store.db.execute(
            "INSERT INTO timeline VALUES (?,?,?,?,?) ON CONFLICT(session,id) DO UPDATE SET last_seq=excluded.last_seq,body=excluded.body",
            (sid, key, value["firstSeq"], seq, json.dumps(value, ensure_ascii=False)),
        )
        changed.append(value)
        return value

    if kind == "user_message":
        node("user:" + body.get("messageId", str(seq)), "user", body)
    elif kind == "assistant_started":
        context.update(messageId=body["messageId"], segmentId=None)
    elif kind == "text_delta":
        if not segment:
            segment = "legacy:" + str(seq)
            context["segmentId"] = segment
        node("text:" + str(mid) + ":" + segment, "assistant", {"text": body.get("text", "")}, "streaming", True)
    elif kind in ("reasoning_started", "reasoning_delta", "reasoning_finished"):
        summary_segment = body.get("segmentId") or "summary"
        node(
            "reasoning:" + str(mid) + ":" + summary_segment,
            "reasoning",
            {"text": body.get("text", ""), "source": "provider_summary"}
            if kind == "reasoning_delta"
            else {"source": "provider_summary"},
            "completed" if kind == "reasoning_finished" else "streaming",
            kind == "reasoning_delta",
        )
    elif kind in ("text_finished", "assistant_finished"):
        for row in store.db.execute("SELECT body FROM timeline WHERE session=? ORDER BY first_seq", (sid,)).fetchall():
            item = json.loads(row[0])
            if (
                item["kind"] in ("assistant", "reasoning")
                and item["status"] == "streaming"
                and item["messageId"] == mid
                and (kind == "assistant_finished" or (item["kind"] == "assistant" and item["segmentId"] == segment))
            ):
                node(
                    item["id"],
                    item["kind"],
                    {"stopReason": body.get("stopReason")},
                    "failed"
                    if body.get("stopReason") in ("length", "error")
                    else "cancelled"
                    if body.get("stopReason") == "aborted"
                    else "completed",
                )
        context["segmentId"] = None
    elif kind in ("tool_preparing", "tool_prepared", "tool_started", "tool_parameters", "tool_finished", "tool_error"):
        request = body.get("requestId", str(seq))
        key = "tool:" + str(run) + ":" + request
        if kind in ("tool_preparing", "tool_prepared"):
            node(key, "tool", {**body, "phase": "preparing" if kind == "tool_preparing" else "ready"}, "streaming")
        elif kind == "tool_started":
            # Legacy text must stop before tool cards; never merge across a call.
            if context.get("segmentId"):
                node("text:" + str(mid) + ":" + context["segmentId"], "assistant", {}, "completed")
                context["segmentId"] = None
            node(key, "tool", {**body, "phase": "executing"}, "running")
        elif kind == "tool_parameters":
            node(key, "tool", {**body, "detailsAvailable": True, "phase": "executing"}, "running")
        else:
            status = "failed" if kind == "tool_error" or body.get("failed") else "completed"
            node(key, "tool", {**body, "phase": "finished"}, status)
    elif kind == "question":
        record = store.find("question", body["id"]) or {}
        node(
            "question:" + body["id"],
            "question",
            {**body, **{k: record[k] for k in ("answer", "approved", "answeredAt") if k in record}},
            "answered" if record.get("answeredAt") else "waiting",
        )
    elif kind == "question_answered":
        node("question:" + body["questionId"], "question", body, "answered")
    elif kind in ("course_created", "course_updated"):
        node("course:" + str(seq), "course", body)
    elif kind == "user_operation":
        node("operation:" + body["operationId"], "operation", body, body.get("status", "running"))
    elif kind in ("compaction_started", "compaction_finished"):
        status = (
            "running"
            if kind == "compaction_started"
            else "cancelled"
            if body.get("cancelled")
            else "failed"
            if body.get("failed")
            else "completed"
        )
        node(
            "compaction:" + str(run) + ":" + body["operationId"],
            "system",
            {**body, "phase": "compaction", "message": body.get("text", "")},
            status,
        )
    elif kind in ("run_failed", "run_cancelled", "interrupted", "run_settled"):
        terminal = (
            "cancelled"
            if kind == "run_cancelled"
            else "interrupted"
            if kind == "interrupted"
            else "failed"
            if kind == "run_failed"
            else "completed"
        )
        for row in store.db.execute("SELECT body FROM timeline WHERE session=? ORDER BY first_seq", (sid,)).fetchall():
            item = json.loads(row[0])
            if item["status"] in ("running", "streaming") and (
                item["kind"] in ("tool", "assistant", "reasoning") or item["data"].get("phase") == "compaction"
            ):
                node(
                    item["id"],
                    item["kind"],
                    {},
                    terminal if item["kind"] != "tool" or terminal != "completed" else "interrupted",
                )
        if kind != "run_settled" or body.get("outstanding"):
            node("system:" + str(seq), "system", body, terminal)
        context.update(messageId=None, segmentId=None)
    store.put("timeline_context", sid, context)
    return changed
