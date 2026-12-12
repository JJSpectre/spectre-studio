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
