"""Exercise the local memory routes against temporary Windows profile folders."""
from unittest.mock import patch

import chats
import study_chat
from test_workspace_routes import RouteCase


class MemoryRouteTests(RouteCase):
    def setUp(self):
        super().setUp()
        self.profile = self.root / "local-app-data"
        self.memory_file = self.profile / "Spectre Studio" / "memory" / "memories.json"
        for setting in (
            patch.dict("os.environ", {"LOCALAPPDATA": str(self.profile)}),
            patch.object(study_chat, "GENERAL_HISTORY", self.root / "general_history"),
        ):
            setting.start()
            self.addCleanup(setting.stop)

    def add(self, text):
        sent = self.post("/api/memory-add", {"text": text})
        self.assertEqual(sent["status"], 200, sent)
        return sent["value"]["entry"]

    def test_list_add_edit_delete_and_list_again(self):
        self.assertEqual(self.post("/api/memories"), {"status": 200, "value": {"memories": []}})
        self.assertFalse(self.memory_file.exists())
        first = self.add("Use short explanations.")
        second = self.add("Prefer Python examples.")
        edited = {"id": first["id"], "text": "Explain with examples."}
        self.assertEqual(self.post("/api/memory-edit", edited),
                         {"status": 200, "value": {"entry": edited}})
        self.assertEqual(self.post("/api/memories")["value"]["memories"], [edited, second])
        self.assertEqual(self.post("/api/memory-delete", {"id": first["id"]}),
                         {"status": 200, "value": {"ok": True}})
        self.assertEqual(self.post("/api/memories")["value"]["memories"], [second])

    def test_saved_memory_survives_start_fresh_and_changes_future_replies(self):
        original = self.add("Prefer examples about astronomy.")
        earlier_question = "An earlier question about woodworking."
        first = self.ask(earlier_question)
        self.assertEqual(first["status"], 200, first)
        chat = first["value"]["chat"]["id"]
        self.assertIn(original["text"], self.model_input())

        self.assertEqual(self.post("/api/general-fresh", {"chat": chat})["status"], 200)
        current_question = "Give me a simple example."
        fresh = self.ask(current_question, chat)
        self.assertEqual(fresh["status"], 200, fresh)
        self.assertIn(original["text"], self.model_input())
        self.assertNotIn(earlier_question, self.model_input())
        self.assertNotIn(first["value"]["answer"], self.model_input())
        self.assertEqual(self.payloads[-1]["messages"][-1],
                         {"role": "user", "content": current_question})

        edited = {**original, "text": "Prefer examples about geology."}
        self.assertEqual(self.post("/api/memory-edit", edited)["status"], 200)
        revised = self.ask("Give me another example.", chat)
        self.assertEqual(revised["status"], 200, revised)
        self.assertIn(edited["text"], self.model_input())
        self.assertNotIn(original["text"], self.model_input())

        self.assertEqual(self.post("/api/memory-delete", {"id": original["id"]})["status"], 200)
        later = self.ask("What should I try next?", chat)
        self.assertEqual(later["status"], 200, later)
        self.assertNotIn(edited["text"], self.model_input())
        self.assertEqual(chats.load_chat(self.chats, chat)["turns"][0]["question"], earlier_question)

    def test_saved_memory_fits_the_model_input_budget(self):
        for index in range(4):
            self.add(f"{index}: " + "example " * 60)
        brief = self.add("Prefer small examples.")
        chosen = {**study_chat.answer_model("chat"), "context": 256}
        with patch.object(study_chat, "answer_model", return_value=chosen):
            sent = self.ask("Show me an example.")

        self.assertEqual(sent["status"], 200, sent)
        self.assertIn(brief["text"], self.model_input())
        payload, = self.payloads
        self.assertLessEqual(study_chat.estimated_model_input_tokens(payload) + payload["max_tokens"],
                             chosen["context"])

    def ask(self, question, chat=None):
        return self.post("/api/ask", {"mode": "general", "question": question, "chat": chat})

    def model_input(self):
        return "\n".join(message["content"] for message in self.payloads[-1]["messages"])

    def test_token_and_origin_are_required_for_every_route(self):
        for path in ("/api/memories", "/api/memory-add", "/api/memory-edit", "/api/memory-delete"):
            for headers in ({"X-Study-Token": None}, {"Origin": "https://example.invalid"}):
                with self.subTest(path=path, headers=headers):
                    self.assertEqual(self.post(path, headers=headers)["status"], 403)
        self.assertFalse(self.memory_file.exists())

    def test_client_cannot_redirect_profile_storage(self):
        other = self.root / "other-profile"
        sent = self.post("/api/memory-add", {
            "text": "My preference", "folder": str(other), "profile": str(other), "path": str(other),
        })
        self.assertEqual(sent["status"], 200, sent)
        self.assertTrue(self.memory_file.exists())
        self.assertFalse(other.exists())

    def test_validation_and_missing_profile_errors_leave_memories_unchanged(self):
        entry = self.add("Keep this")
        for path, data in (
            ("/api/memory-add", {"text": "  "}),
            ("/api/memory-edit", {"id": entry["id"], "text": "x" * 501}),
            ("/api/memory-delete", {"id": "../memories.json"}),
        ):
            with self.subTest(path=path):
                self.assertEqual(self.post(path, data)["status"], 400)
        with patch.dict("os.environ", {"LOCALAPPDATA": ""}):
            self.assertEqual(self.post("/api/memories")["status"], 400)
        self.assertEqual(self.post("/api/memories")["value"]["memories"], [entry])

    def test_corrupt_storage_error_preserves_file(self):
        self.memory_file.parent.mkdir(parents=True)
        self.memory_file.write_text("{truncated", encoding="utf-8")
        self.assertEqual(self.post("/api/memories")["status"], 400)
        self.assertEqual(self.post("/api/memory-add", {"text": "New entry"})["status"], 400)
        self.assertEqual(self.memory_file.read_text(encoding="utf-8"), "{truncated")

    def test_changes_do_not_touch_transcripts_or_call_the_model(self):
        old = chats.save_turn(self.chats, None, {}, {"mode": "general", "question": "Earlier question",
                                                     "answer": "Earlier answer"})
        entry = self.add("Use concise explanations.")
        self.assertEqual(self.post("/api/memory-delete", {"id": entry["id"]})["status"], 200)
        self.assertEqual(self.post("/api/chats")["value"]["chats"], [old])
        self.assertEqual(self.payloads, [])

    def test_list_can_run_during_an_answer_and_changes_wait(self):
        entry = self.add("Keep this until the turn finishes")
        self.assertTrue(study_chat.WORK.acquire(blocking=False))
        try:
            self.assertEqual(self.post("/api/memories")["value"]["memories"], [entry])
            for path, data in (
                ("/api/memory-add", {"text": "New entry"}),
                ("/api/memory-edit", {"id": entry["id"], "text": "Changed"}),
                ("/api/memory-delete", {"id": entry["id"]}),
            ):
                with self.subTest(path=path):
                    self.assertEqual(self.post(path, data)["status"], 409)
        finally:
            study_chat.WORK.release()
        self.assertEqual(self.post("/api/memories")["value"]["memories"], [entry])
