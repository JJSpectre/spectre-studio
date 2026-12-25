"""Proposed shared Chat/General behavior at the real request boundary.

The red test uses /api/chats with shared=true and /api/chat for shared history and
proposes mode=general on /api/ask for Ask anything. All files and replies are synthetic.
"""

import json
from unittest.mock import patch

from pypdf import PdfWriter

import study_chat
from memories import add_memory, profile_folder
from index_report import fingerprint
from test_workspace_routes import RouteCase


CHAT_ID = "f17e000000000001"
OLD_ID = "f17e000000000002"
BOUNDARY_ID = "f17e000000000003"
RECENT_ID = "f17e000000000004"
STAMP = "2026-12-25T10:00:00+00:00"
APPROVED_PATH = "Biology/approved.pdf"
UNSELECTED_PATH = "Biology/unselected.md"
APPROVED_TEXT = "APPROVED-NOTE-FIXTURE"
UNSELECTED_TEXT = "UNSELECTED-NOTE-FIXTURE"
EARLIER_TEXT = "BEFORE-FRESH-FIXTURE"
RECENT_TEXT = "AFTER-FRESH-FIXTURE"


class SharedConversationRoutes(RouteCase):
    def setUp(self):
        super().setUp()
        self.general = self.root / "general_history"
        self.notes = self.root / "notes"
        self.approved = self.notes / APPROVED_PATH
        self.approved.parent.mkdir(parents=True)
        with PdfWriter() as writer:
            writer.add_blank_page(width=100, height=100)
            writer.add_blank_page(width=100, height=100)
            writer.write(self.approved)
        (self.notes / UNSELECTED_PATH).write_text(UNSELECTED_TEXT, encoding="utf-8")
        size, mtime = fingerprint(self.approved)
        self.selected_file = {"path": APPROVED_PATH, "size": size, "mtime": mtime}
        self.source = {"name": APPROVED_PATH + " (PDF page 2)", "text": APPROVED_TEXT,
                       "page_start": 2, "page_end": 2}
        self.chat_path = self.chats / f"{CHAT_ID}.json"
        self.write_json(self.chat_path, {
            "id": CHAT_ID, "title": "Synthetic grounded chat", "created": STAMP, "updated": STAMP,
            "library": {"id": "all", "name": "All libraries"},
            "scope": {"id": "course:Biology", "label": "Biology", "files": [self.selected_file]},
            "turns": [{"asked": STAMP, "mode": "explain", "question": "What does the handout say?",
                       "answer": "The note says " + APPROVED_TEXT + " [1].", "sources": [self.source],
                       "searched": {"label": "Biology", "files": [APPROVED_PATH]}}],
        })
        self.transcript_path = self.general / "transcript.json"
        self.write_json(self.transcript_path, [
            {"kind": "turn", "id": OLD_ID, "created": STAMP, "question": EARLIER_TEXT,
             "answer": "Keep this exchange visible but outside model context."},
            {"kind": "fresh", "id": BOUNDARY_ID, "created": "2026-12-25T10:01:00+00:00"},
            {"kind": "turn", "id": RECENT_ID, "created": "2026-12-25T10:02:00+00:00",
             "question": RECENT_TEXT, "answer": "Keep this exchange in model context.",
             "web": {"phrase": "synthetic query", "engines": ["fixture"],
                     "results": [{"title": "Synthetic result", "url": "https://example.test/result"}]}},
        ])
        self.transcript_before = self.transcript_path.read_bytes()
        passages = [({"course": "Biology", "source": self.source["name"],
                      "page_start": 2, "page_end": 2}, APPROVED_TEXT),
                    ({"course": "Biology", "source": UNSELECTED_PATH}, UNSELECTED_TEXT)]
        metadata = [row for row, _ in passages]
        self.retrieval_scopes = []
        self.opened = []

        def retrieve(query, scope, limit, **options):
            self.retrieval_scopes.append(scope)
            return [(row, text) for row, text in passages
                    if row["course"] in scope.courses and (not scope.sources or row["source"] in scope.sources)]

        for replacement in (
            patch.object(study_chat, "NOTES", self.notes),
            patch.object(study_chat, "GENERAL_HISTORY", self.general),
            patch.object(study_chat, "LAST_COURSE", self.root / "last-course.txt"),
            patch.object(study_chat, "indexed_metadata", return_value=metadata),
            patch.object(study_chat, "index_rows", return_value={"metadatas": metadata, "courses": {"Biology": [0, 1]}}),
            patch.object(study_chat, "search_passages", side_effect=retrieve),
            patch.object(study_chat, "PDF_VIEWS", {}),
            patch.object(study_chat, "OPEN_PDF_WINDOW", lambda url, release: self.opened.append(url)),
            patch.dict("os.environ", {"LOCALAPPDATA": str(self.root / "local-app-data")}),
        ):
            replacement.start()
            self.addCleanup(replacement.stop)

    @staticmethod
    def write_json(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def reopen(self, conversation_id):
        result = self.post("/api/chat", {"id": conversation_id})
        self.assertEqual(result["status"], 200, result)
        return result["value"]

    def shared_general_id(self):
        listing = self.post("/api/chats", {"shared": True})
        self.assertEqual(listing["status"], 200, listing)
        ids = [row["id"] for row in listing["value"]["chats"]]
        self.assertEqual(ids.count(CHAT_ID), 1, ids)
        self.assertEqual(len(ids), 2, "Expected the saved Chat and exactly one legacy General conversation")
        return next(identifier for identifier in ids if identifier != CHAT_ID)

    def continue_grounded(self, **options):
        self.reopen(CHAT_ID)
        return self.post("/api/ask", {"chat": CHAT_ID, "mode": "explain", "scope": "course:Biology",
                                     "question": "Summarize the note.", **options})

    def assert_paused_before_retrieval(self, result):
        self.assertIn(result["status"], (200, 400), result)
        self.assertNotIn("answer", result["value"], result)
        self.assertTrue(result["value"].get("scope_missing") or result["value"].get("error"), result)
        self.assertEqual(self.retrieval_scopes, [])
        self.assertEqual(self.payloads, [])
        self.assertEqual(len(self.reopen(CHAT_ID)["turns"]), 1)

    def test_existing_chat_id_and_pdf_citation_survive_reopen(self):
        before = self.chat_path.read_bytes()
        chat = self.reopen(CHAT_ID)
        self.assertEqual((chat["id"], chat["created"]), (CHAT_ID, STAMP))
        self.assertEqual(chat["turns"][0]["sources"], [{**self.source, "exists": True}])
        result = self.post("/api/open-cited-page", {"chat": CHAT_ID, "turn": 0, "citation": 1})
        self.assertEqual(result["status"], 200, result)
        view, = study_chat.PDF_VIEWS.values()
        self.assertEqual((view["path"], view["start"], view["end"], view["citation"]), (APPROVED_PATH, 2, 2, 1))
        self.assertEqual(len(self.opened), 1)
        self.assertEqual(self.chat_path.read_bytes(), before)

    def test_shared_history_reopens_general_once_and_keeps_turn_ids_and_web_sources(self):
        general_id = self.shared_general_id()
        opened = self.reopen(general_id)
        self.assertEqual(self.shared_general_id(), general_id)
        self.assertEqual(self.reopen(general_id), opened)
        turns = [turn for turn in opened["turns"] if "question" in turn]
        self.assertEqual([turn["id"] for turn in turns], [OLD_ID, RECENT_ID])
        self.assertEqual([turn["question"] for turn in turns], [EARLIER_TEXT, RECENT_TEXT])
        self.assertEqual(turns[1]["web"]["results"], [{"title": "Synthetic result", "url": "https://example.test/result"}])
        with patch.object(study_chat.webbrowser, "open") as open_url:
            source = self.post("/api/general-open-web", {"chat": general_id, "id": RECENT_ID, "index": 0})
        self.assertEqual(source["status"], 200, source)
        open_url.assert_called_once_with("https://example.test/result")
        self.assertEqual(self.transcript_path.read_bytes(), self.transcript_before)

    def test_shared_ask_keeps_start_fresh_boundary_after_reopening_general(self):
        general_id = self.shared_general_id()
        self.reopen(general_id)
        result = self.post("/api/ask", {"chat": general_id, "mode": "general", "question": "Continue the discussion."})
        self.assertEqual(result["status"], 200, result)
        self.assertEqual(result["value"]["chat"]["id"], general_id)
        payload, = self.payloads
        self.assertIn(RECENT_TEXT, json.dumps(payload["messages"]))
        self.assertNotIn(EARLIER_TEXT, json.dumps(payload["messages"]))
        self.assertEqual(self.retrieval_scopes, [])
        self.assertEqual(self.shared_general_id(), general_id)
        turns = [turn for turn in self.reopen(general_id)["turns"] if "question" in turn]
        self.assertEqual([turn["question"] for turn in turns], [EARLIER_TEXT, RECENT_TEXT, "Continue the discussion."])
        self.assertEqual(self.transcript_path.read_bytes(), self.transcript_before)

    def test_legacy_general_boundary_control(self):
        result = self.post("/api/general-ask", {"question": "Continue the discussion."})
        self.assertEqual(result["status"], 200, result)
        payload, = self.payloads
        self.assertIn(RECENT_TEXT, json.dumps(payload["messages"]))
        self.assertNotIn(EARLIER_TEXT, json.dumps(payload["messages"]))
        self.assertEqual(self.retrieval_scopes, [])

    def test_start_fresh_on_a_shared_chat_keeps_its_history_and_saved_memories(self):
        memory = "SHARED-MEMORY-FIXTURE"
        add_memory(profile_folder(), memory)
        first = self.post("/api/ask", {"mode": "general", "question": "Earlier shared question."})
        self.assertEqual(first["status"], 200, first)
        chat_id = first["value"]["chat"]["id"]
        boundary = self.post("/api/general-fresh", {"chat": chat_id})
        self.assertEqual(boundary["status"], 200, boundary)
        after = self.post("/api/ask", {"mode": "general", "chat": chat_id, "question": "Later shared question."})
        self.assertEqual(after["status"], 200, after)
        messages = json.dumps(self.payloads[-1]["messages"])
        self.assertNotIn("Earlier shared question.", messages)
        self.assertIn(memory, messages)
        self.assertEqual([turn["question"] for turn in self.reopen(chat_id)["turns"]],
                         ["Earlier shared question.", "Later shared question."])

    def test_shared_routes_do_not_continue_or_reset_a_code_chat(self):
        code_id = "f17e000000000005"
        code_path = self.chats / f"{code_id}.json"
        self.write_json(code_path, {"id": code_id, "title": "Synthetic Code conversation",
                                    "created": STAMP, "updated": STAMP, "page": "code", "turns": []})
        before = code_path.read_bytes()
        for route, data in (("/api/ask", {"mode": "general", "question": "Hello"}),
                            ("/api/general-fresh", {})):
            with self.subTest(route=route):
                result = self.post(route, {"chat": code_id, **data})
                self.assertEqual(result["status"], 400, result)
                self.assertIn("Code page", result["value"]["error"])
        self.assertEqual(self.payloads, [])
        self.assertEqual(code_path.read_bytes(), before)

    def test_switching_reopened_chat_to_general_does_not_replay_notes(self):
        self.reopen(CHAT_ID)
        result = self.post("/api/ask", {"chat": CHAT_ID, "mode": "general", "question": "Explain this in simple terms."})
        self.assertEqual(result["status"], 200, result)
        self.assertEqual(result["value"]["chat"]["id"], CHAT_ID)
        self.assertEqual(self.retrieval_scopes, [])
        payload, = self.payloads
        self.assertNotIn(APPROVED_TEXT, json.dumps(payload["messages"]))
        self.assertNotIn(UNSELECTED_TEXT, json.dumps(payload["messages"]))
        self.assertEqual(self.reopen(CHAT_ID)["turns"][0]["sources"], [{**self.source, "exists": True}])

    def test_missing_file_selection_cannot_broaden_a_reopened_chat(self):
        result = self.continue_grounded()
        if "answer" not in result["value"]:
            self.assert_paused_before_retrieval(result)
            return
        self.assertEqual(result["value"]["chat"]["id"], CHAT_ID)
        scope, = self.retrieval_scopes
        self.assertEqual(scope.files, (APPROVED_PATH,), "An omitted file selection widened the search to the course")
        self.assertNotIn(UNSELECTED_TEXT, json.dumps(self.payloads))
        self.assertEqual(self.reopen(CHAT_ID)["scope"]["files"][0]["path"], APPROVED_PATH)

    def test_explicitly_requested_available_file_control(self):
        result = self.continue_grounded(scope_files=[self.selected_file])
        self.assertEqual(result["status"], 200, result)
        self.assertEqual(result["value"]["chat"]["id"], CHAT_ID)
        self.assertEqual(result["value"]["sources"], [self.source])
        payload, = self.payloads
        self.assertIn(APPROVED_TEXT, json.dumps(payload["messages"]))
        self.assertNotIn(UNSELECTED_TEXT, json.dumps(payload["messages"]))

    def test_reopened_chat_with_removed_saved_file_pauses_before_search(self):
        self.approved.unlink()
        self.assertEqual(self.reopen(CHAT_ID)["scope"]["files"][0]["state"], "missing")
        self.assert_paused_before_retrieval(self.continue_grounded())

    def test_explicitly_requested_missing_file_control(self):
        self.approved.unlink()
        self.assert_paused_before_retrieval(self.continue_grounded(scope_files=[self.selected_file]))
