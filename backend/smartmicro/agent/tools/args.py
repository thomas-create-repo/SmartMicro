"""Public tool contracts. Stable IDs are distinct from zero-based legacy paths."""

from typing import Annotated, Any, Literal

from pydantic import Field, RootModel, field_validator, model_validator

from backend.smartmicro.domain.course.models import Plan, PlanPage, Teacher, Theme
from backend.smartmicro.domain.shared.model import Model


class Approval(Model):
    stageId: str | None = None
    kind: Literal["plan_approval"]
    question: str = Field(min_length=1)
    plan: Plan
    options: list[str] = Field(default_factory=list)


class QuestionAsk(Model):
    stageId: str | None = None
    kind: Literal["question"]
    question: str = Field(min_length=1)
    options: list[str] = Field(default_factory=list)
    plan: None = None
    candidates: list["CourseCandidate"] = Field(default_factory=list, max_length=20)
    requestText: str = Field(default="", max_length=3000)
    resumeTaskIds: list[str] = Field(default_factory=list, max_length=20)


class CourseCandidate(Model):
    stageId: str
    revision: int = Field(ge=1)
    label: str = Field(min_length=1, max_length=300)


QuestionAsk.model_rebuild()


class Ask(RootModel[Annotated[Approval | QuestionAsk, Field(discriminator="kind")]]):
    pass


class Empty(Model):
    pass


class Skill(Model):
    skill: str | None = Field(default=None, max_length=64, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    skillId: str | None = Field(default=None, max_length=64, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    path: str = Field(default="SKILL.md", min_length=1, max_length=240)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=30000, ge=100, le=50000)

    @model_validator(mode="after")
    def select_skill(self):
        if not self.skill and not self.skillId:
            raise ValueError("必须提供 skill 或 skillId")
        return self


class Search(Model):
    stageId: str | None = None
    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=5, ge=1, le=10)


class Fetch(Model):
    stageId: str | None = None
    url: str | None = Field(default=None, max_length=2048)
    sourceId: str | None = None
    sourceVersion: str | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=12000, ge=100, le=30000)

    @model_validator(mode="after")
    def select(self):
        if bool(self.url) == bool(self.sourceId):
            raise ValueError("url 与 sourceId 必须且只能提供一个")
        if self.sourceId and not self.sourceVersion:
            raise ValueError("续读必须提供 sourceVersion")
        if self.url and (self.sourceVersion or self.offset):
            raise ValueError("初次 URL 抓取不能混入续读版本/偏移")
        return self


class Create(Model):
    approvalId: str | None = None
    theme: Theme = Field(default_factory=Theme)


class ListStages(Model):
    query: str = Field(default="", max_length=300)
    limit: int = Field(default=20, ge=1, le=100)
    cursor: str | None = None
    taskOffset: int = Field(default=0, ge=0)


class StageArg(Model):
    stageId: str


class Read(StageArg):
    detail: Literal["tree", "text", "source"] = "tree"
    sceneId: str | None = None
    path: str = ""
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=12000, ge=100, le=30000)
    revision: int | None = Field(default=None, ge=1)


class Grep(StageArg):
    query: str = Field(min_length=1, max_length=300)
    scope: Literal["text", "source"] = "text"
    sceneId: str | None = None
    limit: int = Field(default=50, ge=1, le=100)
    cursor: str | None = None


class Write(StageArg):
    expectedRevision: int = Field(ge=1)


class RenameStage(Write):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)

    @field_validator("title")
    @classmethod
    def nonblank_title(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("课程名称不能为空")
        return value

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value):
        return value.strip() if value is not None else None


class Target(Model):
    sceneId: str
    elementId: str | None = None
    actionId: str | None = None

    @model_validator(mode="after")
    def exclusive(self):
        if self.elementId and self.actionId:
            raise ValueError("elementId 与 actionId 互斥")
        return self


class OpBase(Model):
    path: str
    target: Target | None = None


class SetOp(OpBase):
    op: Literal["add", "replace", "test"]
    value: Any


class RemoveOp(OpBase):
    op: Literal["remove"]


class TextOp(OpBase):
    op: Literal["replace_text"]
    old: str = Field(min_length=1)
    new: str


class Patch(Write):
    intent: str | None = None
    operations: list[Annotated[SetOp | RemoveOp | TextOp, Field(discriminator="op")]] = Field(
        min_length=1, max_length=50
    )


class Insert(Write):
    operation: Literal["insert"]
    page: PlanPage
    index: int = Field(default=0, ge=0)


class Delete(Write):
    operation: Literal["delete"]
    pageId: str


class Rename(Write):
    operation: Literal["rename"]
    pageId: str
    title: str = Field(min_length=1)


class SetBrief(Write):
    operation: Literal["set_brief"]
    pageId: str
    brief: str = Field(min_length=1, max_length=3000)


class SetSources(Write):
    operation: Literal["set_sources"]
    pageId: str
    sourceIds: list[str] = Field(max_length=20)

    @model_validator(mode="after")
    def unique_sources(self):
        if len(self.sourceIds) != len(set(self.sourceIds)):
            raise ValueError("sourceIds 不能重复")
        return self


class Reorder(Write):
    operation: Literal["reorder"]
    order: list[str] = Field(min_length=1)


class Edit(
    RootModel[Annotated[Insert | Delete | Rename | SetBrief | SetSources | Reorder, Field(discriminator="operation")]]
):
    @model_validator(mode="before")
    @classmethod
    def legacy_defaults(cls, value):
        if not isinstance(value, dict):
            return value
        permitted = {
            "insert": {"page", "index"},
            "delete": {"pageId"},
            "rename": {"pageId", "title"},
            "set_brief": {"pageId", "brief"},
            "set_sources": {"pageId", "sourceIds"},
            "reorder": {"order"},
        }.get(value.get("operation"), set())
        defaults = {
            "page": None,
            "pageId": None,
            "title": None,
            "brief": None,
            "sourceIds": None,
            "index": 0,
            "order": [],
        }
        return {k: v for k, v in value.items() if k not in defaults or k in permitted or v != defaults[k]}


class Generate(Write):
    pageId: str
    brief: str = Field(min_length=1)
    sourceIds: list[str] = Field(default_factory=list)
    mediaIds: list[str] = Field(default_factory=list)


class SceneArg(StageArg):
    sceneId: str


class Actions(SceneArg):
    expectedRevision: int = Field(ge=1)
    guidance: str = ""


class ImagePrompt(StageArg):
    prompt: str = Field(min_length=1, max_length=3000)


class Image(ImagePrompt):
    size: str | None = Field(default=None, pattern=r"^\d{3,4}\*\d{3,4}$")
    ratio: Literal["1:1", "16:9", "9:16", "3:2", "2:3"] | None = None

    @model_validator(mode="after")
    def normalize(self):
        sizes = {"1:1": "1280*1280", "16:9": "1280*720", "9:16": "720*1280", "3:2": "1536*1024", "2:3": "1024*1536"}
        if self.ratio and self.size and sizes[self.ratio] != self.size:
            raise ValueError("ratio 与 size 冲突")
        if self.ratio:
            self.size = self.size or sizes[self.ratio]
        return self


class Voice(Write):
    voiceId: str | None = None
    speed: float | None = Field(default=None, ge=0.5, le=2)
    teacher: Teacher | None = None

    @model_validator(mode="after")
    def select(self):
        if self.teacher and (self.voiceId is not None or self.speed is not None):
            raise ValueError("teacher 与 voiceId/speed 互斥")
        if not self.teacher and not self.voiceId:
            raise ValueError("需要 voiceId 或旧 teacher")
        return self


class TTS(SceneArg):
    actionIds: list[str] | None = Field(default=None, min_length=1)
    force: bool = False


class Preview(SceneArg):
    width: int = Field(default=1280, ge=320, le=1920)
    height: int = Field(default=720, ge=240, le=2160)
    state: dict[str, Any] | None = None


class ProgramCheck(SceneArg):
    mode: Literal["program"] = "program"


class VisualCheck(SceneArg):
    mode: Literal["visual"]
    snapshotId: str
    passed: bool
    findings: list[str]
    uncovered: list[str] = Field(default_factory=list)


class Check(RootModel[Annotated[ProgramCheck | VisualCheck, Field(discriminator="mode")]]):
    @model_validator(mode="before")
    @classmethod
    def default_mode(cls, value):
        if isinstance(value, dict):
            value = {"mode": "program", **value}
            if value["mode"] == "program":
                defaults = {"snapshotId": None, "passed": None, "findings": [], "uncovered": []}
                value = {k: v for k, v in value.items() if k not in defaults or v != defaults[k]}
            return value
        return value
