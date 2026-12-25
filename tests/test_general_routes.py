"""Ask anything questions in Chat: the context they send, Start fresh, and what is saved."""
import json
from unittest.mock import patch

import chats
import study_chat
from test_workspace_routes import RouteCase


class GeneralRouteTests(RouteCase):
    def setUp(self):
        super().setUp()
        for setting in (patch.object(study_chat, "GENERAL_HISTORY", self.root / "general_history"),
                        patch.dict("os.environ", {"LOCALAPPDATA": str(self.root / "local-app-data")})):
            setting.start()
            self.addCleanup(setting.stop)

    def ask(self, question, chat=None):
        return self.post("/api/ask", {"mode": "general", "question": question, "chat": chat})

    def save(self, question, answer, chat=None):
        turn = {"mode": "general", "question": question, "answer": answer}
        return chats.save_turn(self.chats, chat, {}, turn)["id"]

    def test_start_fresh_adds_a_boundary_without_removing_history(self):
        chat = self.save("Earlier question", "Earlier answer")
        sent = self.post("/api/general-fresh", {"chat": chat})
        self.assertEqual(sent["status"], 200, sent)
        self.assertEqual(sent["value"]["entry"]["kind"], "fresh")
        saved = chats.load_chat(self.chats, chat)
        self.assertEqual([turn["question"] for turn in saved["turns"]], ["Earlier question"])
        self.assertEqual(saved["boundaries"], [sent["value"]["entry"]])
        self.assertEqual(chats.shared_context(saved), [])

    def test_start_fresh_waits_for_work_and_needs_a_chat(self):
        chat = self.save("Earlier question", "Earlier answer")
        self.assertTrue(study_chat.WORK.acquire(blocking=False))
        try:
            self.assertEqual(self.post("/api/general-fresh", {"chat": chat})["status"], 409)
        finally:
            study_chat.WORK.release()
        self.assertEqual(self.post("/api/general-fresh")["status"], 400)
        self.assertNotIn("boundaries", chats.load_chat(self.chats, chat))

    def test_start_fresh_keeps_the_local_token_check(self):
        self.assertEqual(self.post("/api/general-fresh", headers={"X-Study-Token": None})["status"], 403)

    def test_the_old_general_routes_are_gone(self):
        for path in ("/api/general-ask", "/api/general-history"):
            with self.subTest(path=path):
                self.assertEqual(self.post(path, {"question": "Hello"})["status"], 404)
        self.assertEqual(self.payloads, [])

    def test_answer_uses_chat_model_and_only_context_after_start_fresh(self):
        chat = self.save("Earlier question", "Earlier answer")
        self.post("/api/general-fresh", {"chat": chat})
        self.save("Current question", "Current answer", chat)

        with patch.object(study_chat, "answer_model", wraps=study_chat.answer_model) as choose:
            sent = self.ask("  Follow-up  ", chat)
        # Through question_model (M8): Chat's model, since the question wasn't sent with Think harder.
        choose.assert_called_once_with("chat", study_chat.CHAT_CHOICE, need_vision=False)
        self.assertEqual(sent["status"], 200, sent)
        self.assertEqual(sent["value"]["model"], "Fake 8B")
        payload, = self.payloads
        self.assertNotIn("tools", payload)
        self.assertEqual(payload["messages"][1:], [
            {"role": "user", "content": "Current question"},
            {"role": "assistant", "content": "Current answer"},
            {"role": "user", "content": "Follow-up"},
        ])
        turn = chats.load_chat(self.chats, chat)["turns"][-1]
        self.assertEqual((turn["question"], turn["answer"]), ("Follow-up", "A made-up answer."))
        self.assertEqual(sent["value"]["chat"]["turn"], turn["id"])

    def test_known_context_keeps_the_latest_exchange_that_fits(self):
        chat = self.save("Large exchange", "x" * 1200)
        self.save("Latest question", "Latest answer", chat)
        chosen = {**study_chat.answer_model("chat"), "context": 256}
        with patch.object(study_chat, "answer_model", return_value=chosen):
            sent = self.ask("Follow-up", chat)
        self.assertEqual(sent["status"], 200, sent)
        payload, = self.payloads
        self.assertEqual([message["content"] for message in payload["messages"][1:]],
                         ["Latest question", "Latest answer", "Follow-up"])
        self.assertEqual(payload["max_tokens"], 64)
        self.assertEqual(len(chats.load_chat(self.chats, chat)["turns"]), 3)

    def test_invalid_question_or_model_error_saves_nothing(self):
        for question in ("  ", "x" * 4001):
            with self.subTest(question_length=len(question)):
                self.assertEqual(self.ask(question)["status"], 400)
        with patch.object(study_chat, "generate_answer", side_effect=study_chat.AppError("Model error")):
            self.assertEqual(self.ask("Hello")["status"], 400)
        self.assertEqual(self.payloads, [])
        self.assertEqual(chats.list_chats(self.chats), [])


class HistorySearchTests(RouteCase):
    """The search beside Chat also looks inside messages, and only reads."""

    def setUp(self):
        super().setUp()
        self.general = self.root / "general_history"
        setting = patch.object(study_chat, "GENERAL_HISTORY", self.general)
        setting.start()
        self.addCleanup(setting.stop)
        self.first = chats.save_turn(self.chats, None, {}, {
            "mode": "explain", "question": "How do brakes work?",
            "answer": "Fluid pressure pushes the pistons, and\nthe CALIPER squeezes the pads.",
            "reasoning": "hidden thinking"})["id"]
        self.second = chats.save_turn(self.chats, None, {}, {
            "mode": "general", "question": "What is a caliper?", "answer": "A clamp."})["id"]

    def search(self, text):
        sent = self.post("/api/chat-search", {"text": text})
        self.assertEqual(sent["status"], 200, sent)
        return sent["value"]["matches"]

    def test_questions_and_answers_match_in_any_case_with_an_excerpt(self):
        found = self.search("  caliper ")
        self.assertEqual(set(found), {self.first, self.second})
        self.assertIn("the CALIPER squeezes", found[self.first])
        self.assertIn("What is a caliper?", found[self.second])
        self.assertEqual(set(self.search("pistons, and the")), {self.first})   # across a line break

    def test_only_messages_are_searched_and_text_is_taken_literally(self):
        for text in ("hidden thinking", "explain", ".*", "nothing like this"):
            with self.subTest(text=text):
                self.assertEqual(self.search(text), {})

    def test_the_old_general_conversation_is_searched_without_changing_it(self):
        self.general.mkdir()
        path = self.general / "transcript.json"
        path.write_text(json.dumps([{"kind": "turn", "id": "f17e000000000002", "created": "2026-12-25T10:00:00+00:00",
                                     "question": "Old question", "answer": "This is an answer about gearboxes."}]), encoding="utf-8")
        before = path.read_bytes()
        self.assertEqual(self.search("gearbox"), {"general": "…answer about gearboxes."})
        self.assertEqual(path.read_bytes(), before)

    def test_a_damaged_chat_is_skipped(self):
        (self.chats / "f17e000000000009.json").write_text("{truncated caliper", encoding="utf-8")
        self.assertEqual(set(self.search("caliper")), {self.first, self.second})

    def test_bad_text_and_a_missing_token_are_refused(self):
        for text in (None, "", "   ", 5, "x" * 121):
            with self.subTest(text=text):
                self.assertEqual(self.post("/api/chat-search", {"text": text})["status"], 400)
        self.assertEqual(self.post("/api/chat-search", {"text": "caliper"}, headers={"X-Study-Token": None})["status"], 403)

    def test_searching_does_not_wait_for_an_answer(self):
        self.assertTrue(study_chat.WORK.acquire(blocking=False))
        try:
            self.assertEqual(set(self.search("caliper")), {self.first, self.second})
        finally:
            study_chat.WORK.release()
