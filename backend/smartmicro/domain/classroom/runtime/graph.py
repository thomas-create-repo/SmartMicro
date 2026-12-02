"""Checkpointed director/actor graph. Browser effects never count as success on send."""

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, START, StateGraph

from backend.smartmicro.domain.classroom.llm import ClassroomModel

from .common import RoundState


class ClassroomGraphMixin:
    def __init__(self, rooms, model=None):
        self.rooms, self.store, self.config = rooms, rooms.store, rooms.config
        rooms.runtime = self
        self.model = model or ClassroomModel(self.config)
        self.graph = None
        self.checkpoints = None
        self.tasks, self.locks, self.watchers = {}, {}, {}

    async def initialize(self):
        if self.graph is not None:
            return
        self.checkpoints = AsyncSqliteSaver.from_conn_string(
            str(self.config.data_dir / "classroom-checkpoints.sqlite3")
        )
        saver = await self.checkpoints.__aenter__()
        builder = StateGraph(RoundState)
        for name in (
            "director",
            "actor",
            "prepare_tool",
            "wait_tool",
            "prepare_audio",
            "wait_audio",
            "wait_user",
            "end_dialogue",
        ):
            builder.add_node(name, getattr(self, name))
        builder.add_edge(START, "director")
        builder.add_conditional_edges(
            "director",
            lambda s: "end_dialogue" if s["actor"] == "end" else "wait_user" if s["actor"] == "wait" else "actor",
        )
        builder.add_conditional_edges(
            "actor",
            lambda s: (
                "wait_user"
                if s["actor"] == "wait"
                else "prepare_audio"
                if s["chunks"]
                else "prepare_tool"
                if s["result"]["calls"]
                else "director"
            ),
        )
        builder.add_conditional_edges(
            "prepare_tool",
            lambda s: (
                "wait_tool"
                if s.get("pendingId")
                else "prepare_tool"
                if s["callIndex"] < len(s["result"]["calls"])
                else "actor"
            ),
        )
        builder.add_conditional_edges(
            "wait_tool", lambda s: "prepare_tool" if s["callIndex"] < len(s["result"]["calls"]) else "actor"
        )
        builder.add_edge("prepare_audio", "wait_audio")
        builder.add_conditional_edges(
            "wait_audio",
            lambda s: (
                "prepare_audio"
                if s["chunkIndex"] < len(s["chunks"])
                else "prepare_tool"
                if s["result"]["calls"]
                else "director"
            ),
        )
        builder.add_edge("wait_user", "director")
        builder.add_edge("end_dialogue", END)
        self.graph = builder.compile(checkpointer=saver)
        # No external calls during recovery; preserve checkpoints and saved media.
        for op in self.store.list("learning_op"):
            if op["state"] == "running":
                self.rooms.finish_op(op, "unknown", {"error": "服务重启，操作结果待核实"})
        for session in self.store.list("learning"):
            if session["ownerId"] != self.rooms.request_scope.owner_id:
                continue
            if session["state"] not in ("paused", "version_conflict", "waiting_lesson", "waiting_user"):
                self.rooms.update(
                    session["id"], state="interrupted", error="课堂已恢复，请选择继续互动或继续讲课；不会自动播放"
                )
                self.rooms.set_dialogue_status(session["id"], "interrupted", "service_restart")
                self.rooms.emit(session["id"], "interrupted", {"message": "服务重启，已保存课堂保留"})
        self.store.db.execute("DELETE FROM records WHERE kind='learning_control'")

    def graph_config(self, cid):
        return {"configurable": {"thread_id": cid}, "recursion_limit": 250}

    async def close(self):
        for cid in list(self.tasks):
            await self.cancel(cid, preserve_pending=True)
        if self.checkpoints:
            await self.checkpoints.__aexit__(None, None, None)
        await self.model.close()
