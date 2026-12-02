"""Direct contract tests for the store repositories introduced by the refactor."""

import tempfile
import unittest
from pathlib import Path

from backend.smartmicro.infra.store import Store


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / "repositories.sqlite3")
        self.store.put("session", "s1", {"id": "s1", "createdAt": "2026-01-01T00:00:00+00:00"})

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def test_timeline_repository_round_trip_and_paging(self):
        repo = self.store.timeline_repo
        first = {"id": "first", "firstSeq": 1, "lastSeq": 1, "status": "completed"}
        repo.save("s1", "first", first)
        self.assertEqual(repo.get("s1", "first"), first)

        second = {"id": "second", "firstSeq": 2, "lastSeq": 2, "status": "completed"}
        repo.save("s1", "second", second)
        self.assertEqual([node["id"] for node in repo.list("s1")], ["first", "second"])
        self.assertEqual([node["id"] for node in repo.page("s1", 3, 1)], ["second"])

        updated = {**first, "lastSeq": 3, "status": "streaming"}
        repo.save("s1", "first", updated)
        self.assertEqual(repo.get("s1", "first")["lastSeq"], 3)

    def test_event_repository_batch_and_sdk_projection(self):
        self.store.event("s1", "run_started", {"runId": "r1"})
        self.store.event("s1", "tool_start", {"runId": "r1", "toolCallId": "call-1"}, source="pi")

        self.assertEqual(self.store.event_repo.max_seq("s1"), 2)
        batch = self.store.event_repo.batch("s1")
        self.assertEqual([event["seq"] for event in batch], [1, 2])
        self.assertEqual(self.store.event_repo.max_created("s1", "fallback"), max(e["createdAt"] for e in batch))
        self.assertEqual(self.store.event_repo.sdk_events("s1", "r1", "call-1"), {"tool_start": 2})

    def test_learning_event_repository_filters_and_tool_details(self):
        repo = self.store.learning_repo
        repo.ensure_schema()
        repo.append(
            "c1",
            {
                "eventId": "e1",
                "dialogueId": "d1",
                "kind": "tool_start",
                "roundId": "r1",
                "toolCallId": "call-1",
                "data": {"parameters": {"sceneId": "s1"}},
            },
        )
        repo.append(
            "c1",
            {
                "eventId": "e2",
                "dialogueId": "d1",
                "kind": "tool_end",
                "roundId": "r1",
                "toolCallId": "call-1",
                "data": {"result": {"ok": True}},
            },
        )
        repo.append(
            "c1",
            {
                "eventId": "e3",
                "dialogueId": "d1",
                "kind": "message_end",
                "speakerId": "teacher",
                "data": {"text": "hello"},
            },
        )

        self.assertEqual([event["eventId"] for event in repo.list("c1")], ["e1", "e2", "e3"])
        self.assertEqual([event["eventId"] for event in repo.list("c1", dialogue="d1")], ["e1", "e2", "e3"])
        self.assertEqual(
            repo.tool_details("c1", dialogue="d1", round_id="r1", call_id="call-1"),
            {
                "parameters": {"sceneId": "s1"},
                "result": {"ok": True},
            },
        )
        self.assertEqual([event["eventId"] for event in repo.recent_messages("c1", "d1")], ["e3"])
        self.assertEqual([event["eventId"] for event in repo.messages("c1", "d1")], ["e3"])

    def test_dialogue_repository_paginates_by_creation_and_id(self):
        repo = self.store.dialogue_repo
        for index in range(3):
            self.store.put(
                "learning_dialogue",
                f"d{index}",
                {
                    "id": f"d{index}",
                    "ownerId": "local",
                    "stageId": "stage-1",
                    "createdAt": f"2026-01-0{index + 1}T00:00:00+00:00",
                },
            )
        page = repo.list_for_stage("local", "stage-1", limit=2)
        self.assertEqual([item["id"] for item in page], ["d0", "d1"])
        next_page = repo.list_for_stage("local", "stage-1", cursor=(page[-1]["createdAt"], page[-1]["id"]), limit=2)
        self.assertEqual([item["id"] for item in next_page], ["d2"])
        self.assertEqual(repo.list_for_stage("other", "stage-1"), [])


if __name__ == "__main__":
    unittest.main()
