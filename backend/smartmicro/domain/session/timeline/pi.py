from __future__ import annotations

import json
from datetime import datetime

from .legacy import project_legacy
from .targets import target_context


def project(store, event):
    if event.get("version", 1) < 2:
        return project_legacy(store, event)
    sid, run, seq = event["sessionId"], event.get("runId"), event["seq"]
    body = event["data"]
    kind = event.get("eventType") or event["kind"]
    changed = []

    def node(key, category, updates, status="completed", append=False):
        row = store.db.execute("SELECT body FROM timeline WHERE session=? AND id=?", (sid, key)).fetchone()
        value = (
            json.loads(row[0])
            if row
            else {
                "id": key,
                "source": "pi",
                "sessionId": sid,
                "runId": run,
                "messageId": body.get("messageId"),
                "segmentId": str(body.get("contentIndex")) if body.get("contentIndex") is not None else None,
                "toolCallId": body.get("toolCallId"),
                "kind": category,
                "firstSeq": seq,
                "createdAt": event["createdAt"],
                "data": {},
            }
        )
        if append:
            updates = {**updates, "text": value["data"].get("text", "") + updates.get("text", "")}
        value["data"].update(updates)
        value.update(lastSeq=seq, updatedAt=event["createdAt"], status=status)
        store.db.execute(
            "INSERT INTO timeline VALUES (?,?,?,?,?) ON CONFLICT(session,id) DO UPDATE SET last_seq=excluded.last_seq,body=excluded.body",
            (sid, key, value["firstSeq"], seq, json.dumps(value, ensure_ascii=False)),
        )
        changed.append(value)
        return value

    if event.get("source") != "pi":
        # Workbench can annotate delivery/answer/interruption, never invent an Agent result.
        if kind == "question_answered":
            key = "question:" + body["questionId"]
            if store.db.execute("SELECT 1 FROM timeline WHERE session=? AND id=?", (sid, key)).fetchone():
                node(key, "question", body, "answered")
        if kind in ("run_failed", "run_cancelled", "interrupted"):
            for row in store.db.execute("SELECT body FROM timeline WHERE session=?", (sid,)).fetchall():
                item = json.loads(row[0])
                if (
                    item.get("source") == "pi"
                    and (not run or item["runId"] == run)
                    and item["status"] in ("running", "streaming")
                ):
                    status = "cancelled" if kind == "run_cancelled" else "interrupted"
                    node(
                        item["id"],
                        item["kind"],
                        {
                            "workspaceStatus": status,
                            "sdkStatus": item["status"],
                            "interruption": body.get("error")
                            or body.get("message")
                            or "执行已中断，未收到 SDK 结束结果",
                        },
                        status,
                    )
        return changed
    mid = body.get("messageId")
    ci = str(body.get("contentIndex", 0))

    def text_key(index):
        return "pi:text:" + str(run) + ":" + str(mid) + ":" + str(index)

    def thinking_key(index):
        return "pi:thinking:" + str(run) + ":" + str(mid) + ":" + str(index)

    def tool_key(id):
        return "tool:" + str(run) + ":" + str(id)

    if kind == "message_start" and body.get("role") == "user":
        m = body.get("message", {})
        content = m.get("content", "")
        text = (
            content
            if isinstance(content, str)
            else "".join(c.get("text", "") for c in content if c.get("type") == "text")
        )
        node("user:" + str(mid), "user", {"text": text})
    elif kind == "message_update":
        subtype = body.get("updateType", "")
        if subtype == "text_delta":
            node(text_key(ci), "assistant", {"text": body.get("delta", "")}, "streaming", True)
        elif subtype == "text_end":
            node(text_key(ci), "assistant", {}, "completed")
        elif subtype.startswith("thinking_"):
            updates = {"source": "pi", "format": "thinking", "publicSummary": False}
            if body.get("textAvailable") or isinstance(body.get("delta"), str) or isinstance(body.get("text"), str):
                updates["textAvailable"] = True
            if subtype == "thinking_delta" and isinstance(body.get("delta"), str):
                updates["text"] = body["delta"]
            if subtype == "thinking_end" and isinstance(body.get("text"), str):
                updates["text"] = body["text"]
            node(
                thinking_key(ci),
                "reasoning",
                updates,
                "completed" if subtype == "thinking_end" else "streaming",
                subtype == "thinking_delta",
            )
        elif subtype.startswith("toolcall_") and body.get("toolCallId"):
            key = tool_key(body["toolCallId"])
            prior = store.db.execute("SELECT body FROM timeline WHERE session=? AND id=?", (sid, key)).fetchone()
            count = (json.loads(prior[0])["data"].get("argumentChars", 0) if prior else 0) + body.get("deltaChars", 0)
            data = {
                "name": body["toolName"],
                "phase": "ready" if subtype == "toolcall_end" else "preparing",
                "argumentChars": count,
            }
            if "args" in body:
                data.update(target_context(body["args"], store))
                data["detailsAvailable"] = True
                store.capture_tool(event, parameters=body["args"])
            node(key, "tool", data, "streaming")
    elif kind == "message_end" and body.get("role") == "assistant":
        status = (
            "failed"
            if body.get("stopReason") in ("length", "error")
            else "cancelled"
            if body.get("stopReason") == "aborted"
            else "completed"
        )
        for index, c in enumerate(body.get("content", [])):
            if c["type"] == "text":
                node(
                    text_key(index),
                    "assistant",
                    {"text": c["text"], "stopReason": body.get("stopReason"), "error": body.get("errorMessage")},
                    status,
                )
            elif c["type"] == "thinking" and isinstance(c.get("thinking"), str):
                node(
                    thinking_key(index),
                    "reasoning",
                    {
                        "source": "pi",
                        "format": "thinking",
                        "publicSummary": False,
                        "textAvailable": True,
                        "text": c["thinking"],
                        "stopReason": body.get("stopReason"),
                    },
                    status,
                )
            elif c["type"] == "toolCall":
                key = tool_key(c["id"])
                row = store.db.execute("SELECT body FROM timeline WHERE session=? AND id=?", (sid, key)).fetchone()
                if not row or json.loads(row[0])["status"] == "streaming":
                    store.capture_tool({**event, "data": {**body, "toolCallId": c["id"]}}, parameters=c["arguments"])
                    node(
                        key,
                        "tool",
                        {
                            "name": c["name"],
                            "detailsAvailable": True,
                            "phase": "ready",
                            **target_context(c["arguments"], store),
                        },
                        "streaming",
                    )
        for row in store.db.execute("SELECT body FROM timeline WHERE session=?", (sid,)).fetchall():
            item = json.loads(row[0])
            if item["messageId"] == mid and item["kind"] == "reasoning" and item["status"] == "streaming":
                node(item["id"], "reasoning", {}, status)
    elif kind.startswith("tool_execution_"):
        key = tool_key(body["toolCallId"])
        name = body["toolName"]
        if kind == "tool_execution_start":
            store.capture_tool(event, parameters=body.get("args", {}))
            args = body.get("args", {})
            context = target_context(args, store)
            node(
                key,
                "tool",
                {
                    "name": name,
                    "phase": "executing",
                    "detailsAvailable": True,
                    "executingAt": event["createdAt"],
                    **context,
                },
                "running",
            )
        elif kind == "tool_execution_update":
            row = store.db.execute("SELECT body FROM timeline WHERE session=? AND id=?", (sid, key)).fetchone()
            if row and json.loads(row[0])["data"].get("phase") == "finished":
                return changed
            node(key, "tool", {"name": name, "progress": body.get("partialResult")}, "running")
        elif kind == "tool_execution_end":
            result = body.get("result") or {}
            detail = result.get("details") or {}
            data = detail.get("data")
            store.capture_tool(event, result=result)
            row = store.db.execute("SELECT body FROM timeline WHERE session=? AND id=?", (sid, key)).fetchone()
            prior = json.loads(row[0]) if row else None
            ended = datetime.fromisoformat(event["createdAt"])
            started = datetime.fromisoformat(prior["data"].get("executingAt", prior["createdAt"])) if prior else ended
            err = (
                data
                if isinstance(data, dict) and "code" in data
                else {
                    "message": " ".join(c.get("text", "") for c in result.get("content", []) if c.get("type") == "text")
                }
                if body.get("isError")
                else None
            )
            updates = {
                "name": name,
                "phase": "finished",
                "detailsAvailable": True,
                "failed": bool(body.get("isError")),
                "error": err,
                "durationMs": max(0, round((ended - started).total_seconds() * 1000)),
                "preparationMs": max(
                    0, round((started - datetime.fromisoformat(prior["createdAt"])).total_seconds() * 1000)
                )
                if prior
                else 0,
            }
            if isinstance(data, dict) and data.get("passed") is False and not body.get("isError"):
                updates["conclusion"] = "发现问题"
            node(
                key,
                "tool",
                updates,
                "failed" if body.get("isError") else "partial" if detail.get("status") == "partial" else "completed",
            )
            if name == "ask_user" and not body.get("isError") and isinstance(data, dict) and data.get("id"):
                q = store.find("question", data["id"]) or {}
                node(
                    "question:" + data["id"],
                    "question",
                    {**data, **{k: q[k] for k in ("answer", "approved", "answeredAt") if k in q}},
                    "answered" if q.get("answeredAt") else "waiting",
                )
    elif kind in ("compaction_start", "compaction_end", "auto_retry_start", "auto_retry_end"):
        end = kind.endswith("_end")
        phase = "compaction" if kind.startswith("compaction") else "retry"
        status = "completed" if end else "running"
        if body.get("aborted"):
            status = "cancelled"
        elif end and (body.get("errorMessage") and not body.get("willRetry") or body.get("success") is False):
            status = "failed"
        node(
            "pi:status:" + str(run) + ":" + str(body.get("operationId", phase)),
            "system",
            {
                **body,
                "phase": phase,
                "message": ("上下文整理" if phase == "compaction" else "模型重试") + ("结束" if end else "中…"),
            },
            status,
        )
    return changed
