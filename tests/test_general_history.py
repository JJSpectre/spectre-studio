"""Reading the transcript the old General page left behind. Chat shows it; nothing writes to it any more."""
import json
import tempfile
import unittest
from pathlib import Path

import chats

TRANSCRIPT = [
    {"kind": "turn", "id": "f17e000000000002", "created": "2026-12-25T10:00:00+00:00", "question": "First",
     "answer": "Earlier answer"},
    {"kind": "fresh", "id": "f17e000000000003", "created": "2026-12-25T10:01:00+00:00"},
]


class GeneralHistoryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name) / "general_history"
        self.path = self.folder / "transcript.json"

    def test_missing_transcript_is_empty(self):
        self.assertEqual(chats.load_general(self.folder), [])
        self.assertFalse(self.path.exists())

    def test_saved_transcript_is_read_with_its_boundaries(self):
        self.folder.mkdir()
        self.path.write_text(json.dumps(TRANSCRIPT), encoding="utf-8")
        self.assertEqual(chats.load_general(self.folder), TRANSCRIPT)

    def test_damaged_transcript_is_refused_and_preserved(self):
        self.folder.mkdir()
        for text in ("{truncated", "{}", json.dumps([{"kind": "turn", "id": "../x"}])):
            with self.subTest(text=text):
                self.path.write_text(text, encoding="utf-8")
                with self.assertRaises(chats.ChatProblem):
                    chats.load_general(self.folder)
                self.assertEqual(self.path.read_text(encoding="utf-8"), text)
