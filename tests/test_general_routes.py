from unittest.mock import patch

import chats
import study_chat
from test_workspace_routes import RouteCase


class GeneralRouteTests(RouteCase):
    def setUp(self):
        super().setUp()
        self.general = self.root / "general_history"
        storage = patch.object(study_chat, "GENERAL_HISTORY", self.general, create=True)
        storage.start()
        self.addCleanup(storage.stop)
        profile = patch.dict("os.environ", {"LOCALAPPDATA": str(self.root / "local-app-data")})
        profile.start()
        self.addCleanup(profile.stop)

    def test_start_fresh_adds_a_boundary_without_removing_history(self):
        self.assertEqual(self.post("/api/general-history"),
                         {"status": 200, "value": {"transcript": []}})
        first = chats.save_general_turn(self.general, "Earlier question", "Earlier answer")
        sent = self.post("/api/general-fresh")
        self.assertEqual(sent["status"], 200)
        marker = sent["value"]["entry"]
        self.assertEqual(marker["kind"], "fresh")
        self.assertEqual(self.post("/api/general-history")["value"]["transcript"],
                         [first, marker])
        self.assertEqual(chats.general_context(chats.load_general(self.general)), [])
        self.assertEqual(self.post("/api/chats")["value"]["chats"], [])

    def test_history_remains_readable_while_start_fresh_waits_for_work(self):
        self.assertTrue(study_chat.WORK.acquire(blocking=False))
        try:
            self.assertEqual(self.post("/api/general-history")["status"], 200)
            self.assertEqual(self.post("/api/general-fresh")["status"], 409)
        finally:
            study_chat.WORK.release()
        self.assertEqual(chats.load_general(self.general), [])

    def test_general_routes_keep_the_local_token_check(self):
        for path in ("/api/general-history", "/api/general-fresh"):
            with self.subTest(path=path):
                self.assertEqual(self.post(path, headers={"X-Study-Token": None})["status"], 403)
        self.assertFalse(self.general.exists())

    def test_answer_uses_chat_model_and_only_context_after_start_fresh(self):
        chats.save_general_turn(self.general, "Earlier question", "Earlier answer")
        self.post("/api/general-fresh")
        chats.save_general_turn(self.general, "Current question", "Current answer")

        with patch.object(study_chat, "answer_model", wraps=study_chat.answer_model) as choose:
            sent = self.post("/api/general-ask", {"question": "  Follow-up  "})
        # Through question_model (M8): Chat's model, since the question wasn't sent with Think harder.
        choose.assert_called_once_with("chat", study_chat.CHAT_CHOICE, need_vision=False)
        self.assertEqual(sent["status"], 200)
        self.assertEqual(sent["value"]["model"], "Fake 8B")
        payload, = self.payloads
        self.assertNotIn("tools", payload)
        self.assertEqual(payload["messages"][1:], [
            {"role": "user", "content": "Current question"},
            {"role": "assistant", "content": "Current answer"},
            {"role": "user", "content": "Follow-up"},
        ])
        entry = chats.load_general(self.general)[-1]
        self.assertEqual(sent["value"]["entry"], entry)
        self.assertEqual(entry["answer"], "A made-up answer.")

    def test_known_context_keeps_the_latest_exchange_that_fits(self):
        chats.save_general_turn(self.general, "Large exchange", "x" * 1200)
        chats.save_general_turn(self.general, "Latest question", "Latest answer")
        chosen = {**study_chat.answer_model("chat"), "context": 256}
        with patch.object(study_chat, "answer_model", return_value=chosen):
            sent = self.post("/api/general-ask", {"question": "Follow-up"})
        self.assertEqual(sent["status"], 200)
        payload, = self.payloads
        self.assertEqual([message["content"] for message in payload["messages"][1:]],
                         ["Latest question", "Latest answer", "Follow-up"])
        self.assertEqual(payload["max_tokens"], 64)
        self.assertEqual(len(chats.load_general(self.general)), 3)

    def test_invalid_question_or_model_error_does_not_append_a_turn(self):
        for question in ("  ", "x" * 4001):
            with self.subTest(question_length=len(question)):
                self.assertEqual(self.post("/api/general-ask", {"question": question})["status"], 400)
        with patch.object(study_chat, "generate_answer", side_effect=study_chat.AppError("Model error")):
            self.assertEqual(self.post("/api/general-ask", {"question": "Hello"})["status"], 400)
        self.assertEqual(self.payloads, [])
        self.assertEqual(chats.load_general(self.general), [])
