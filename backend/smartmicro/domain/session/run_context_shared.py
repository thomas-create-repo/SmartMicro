"""Shared run-context constants and issue identity."""

from contextvars import ContextVar

from backend.smartmicro.domain.shared.model import digest

active_operation = ContextVar("active_operation", default=None)
WRITE_TOOLS = {
    "rename_stage",
    "patch_stage",
    "edit_deck",
    "set_teacher_voice",
    "generate_image",
    "generate_scene",
    "generate_actions",
    "generate_tts",
    "render_scene_preview",
    "check_scene",
    "web_search",
    "fetch_url",
}


def issue_key(issue):
    return digest({k: issue.get(k) for k in ("slotId", "sceneId", "code", "status", "actionId", "mode")})


__all__ = ["WRITE_TOOLS", "active_operation", "issue_key"]
