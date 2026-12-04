from __future__ import annotations

from typing import TYPE_CHECKING

from ..shared.model import digest

if TYPE_CHECKING:
    from .models import Action, Scene, Stage, Teacher


def audio_signature(action: Action, teacher: Teacher | None) -> str:
    return digest({"text": action.text, "teacher": teacher.model_dump() if teacher else None})


def scene_fingerprint(stage: Stage, scene: Scene) -> str:
    payload = scene.model_dump()
    payload["actions"] = [inspection_action(a) for a in scene.actions]
    return digest(
        {
            "scene": payload,
            "theme": stage.theme.model_dump(),
            "teacher": stage.teacher.model_dump() if stage.teacher else None,
            "sources": [s.model_dump() for s in stage.sources if s.id in scene.sourceIds],
            "planPage": next((p.model_dump() for p in stage.approvedPlan.pages if p.id == scene.planPageId), None),
            "audience": stage.approvedPlan.audience,
            "objectives": stage.approvedPlan.objectives,
        }
    )


def inspection_digest(value):
    # Pydantic defaults may be ints while a reloaded record contains floats.
    # Equal numeric values must not make persisted reports instantly stale.
    def normalize(v):
        if isinstance(v, float) and v.is_integer():
            return int(v)
        if isinstance(v, dict):
            return {k: normalize(x) for k, x in v.items()}
        if isinstance(v, list):
            return [normalize(x) for x in v]
        return v

    return digest(normalize(value))


def inspection_action(action):
    # Adding optional marker fields must not expire old reports on unchanged actions.
    return action.model_dump(exclude={"topic", "prompt", "initiatorId"} if action.type != "discussion" else set())


def render_fingerprint(stage, scene, width=1280, height=720, state=None, store=None):
    media = []
    if store and scene.type == "slide":
        for element in scene.content.elements:
            if element.type == "image":
                m = store.find("media", element.mediaId) or {}
                media.append({"id": element.mediaId, "sha256": m.get("sha256")})
    return inspection_digest(
        {
            "version": 2,
            "content": scene.content.model_dump(),
            "theme": stage.theme.model_dump(),
            "media": media,
            "viewport": {"width": width, "height": height},
            "state": state
            if state is not None
            else scene.content.initialState
            if scene.type == "interactive"
            else None,
        }
    )


def visual_fingerprint(stage, scene, store=None):
    actions = [
        {
            k: v
            for k, v in inspection_action(a).items()
            if k not in ("audioId", "audioSignature", "audioStatus", "duration")
        }
        for a in scene.actions
    ]
    return inspection_digest(
        {
            "version": 2,
            "render": render_fingerprint(stage, scene, store=store),
            "actions": actions,
            "sources": [s.model_dump() for s in stage.sources if s.id in scene.sourceIds],
            "planPage": next(p.model_dump() for p in stage.approvedPlan.pages if p.id == scene.planPageId),
            "audience": stage.approvedPlan.audience,
            "objectives": stage.approvedPlan.objectives,
        }
    )


def program_fingerprint(stage, scene, store=None):
    from backend.smartmicro.infra.blob import media_ref, media_store

    resources = []
    ids = [a.audioId for a in scene.actions if a.audioId]
    if scene.type == "slide":
        ids += [e.mediaId for e in scene.content.elements if e.mediaId]
    if store:
        for id in ids:
            m = store.find("media", id) or {}
            resources.append(
                {
                    "id": id,
                    "sha256": m.get("sha256"),
                    "readable": bool(media_store().exists(media_ref(m)) if m.get("file") or m.get("blob") else False),
                }
            )
    return inspection_digest(
        {
            "version": 2,
            "semantic": visual_fingerprint(stage, scene, store),
            "actions": [inspection_action(a) for a in scene.actions],
            "teacher": stage.teacher.model_dump() if stage.teacher else None,
            "resources": resources,
            "protocolCoverage": "1280x720;375x812;declared-presets;manual-controls;drag-probes;widget-ack",
        }
    )


def report_matches(report, stage, scene, store=None):
    if report.get("fingerprintVersion", 1) == 1:
        return report.get("fingerprint") == scene_fingerprint(stage, scene)
    expected = (
        visual_fingerprint(stage, scene, store)
        if report["mode"] == "visual"
        else program_fingerprint(stage, scene, store)
    )
    return report.get("fingerprint") == expected
