import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import chats


class GeneralHistoryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name) / "general_history"
        self.path = self.folder / "transcript.json"

    def test_missing_transcript_is_empty_and_a_turn_round_trips(self):
        self.assertEqual(chats.load_general(self.folder), [])
        self.assertFalse(self.path.exists())
        entry = chats.save_general_turn(self.folder, "Question", "Answer")
        transcript = chats.load_general(self.folder)
        self.assertEqual(transcript, [entry])
        self.assertEqual(chats.general_context(transcript), [entry])

    def test_latest_start_fresh_marker_limits_context_and_preserves_history(self):
        first = chats.save_general_turn(self.folder, "First", "Earlier answer")
        boundary = chats.start_general_fresh(self.folder)
        self.assertEqual(chats.general_context(chats.load_general(self.folder)), [])
        second = chats.save_general_turn(self.folder, "Second", "New answer")
        newest = chats.start_general_fresh(self.folder)
        third = chats.save_general_turn(self.folder, "Third", "Latest answer")

        transcript = chats.load_general(self.folder)
        self.assertEqual(transcript, [first, boundary, second, newest, third])
        self.assertEqual(chats.general_context(transcript), [third])

    def test_damaged_transcript_is_preserved(self):
        self.folder.mkdir()
        self.path.write_text("{truncated", encoding="utf-8")
        with self.assertRaises(chats.ChatProblem):
            chats.start_general_fresh(self.folder)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{truncated")

    def test_failed_write_leaves_the_previous_transcript(self):
        first = chats.save_general_turn(self.folder, "First", "Answer")
        with patch("chats.os.replace", side_effect=OSError("Disk write failed")):
            with self.assertRaises(OSError):
                chats.save_general_turn(self.folder, "Second", "Answer")
        self.assertEqual(chats.load_general(self.folder), [first])
        self.assertEqual(list(self.folder.iterdir()), [self.path])
