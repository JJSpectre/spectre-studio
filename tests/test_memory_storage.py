"""Private memory storage tests. Every write targets a temporary profile."""
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import memories


class MemoryStorageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.folder = self.base / "profile-a" / "Spectre Studio" / "memory"
        self.path = self.folder / "memories.json"

    def test_profile_path_uses_local_app_data(self):
        with patch.dict("os.environ", {"LOCALAPPDATA": str(self.base / "profile-a")}):
            self.assertEqual(memories.profile_folder(), self.folder)
        with patch.dict("os.environ", {"LOCALAPPDATA": ""}):
            with self.assertRaises(memories.MemoryProblem):
                memories.profile_folder()

    def test_empty_folder_and_saved_entry_round_trip(self):
        self.assertEqual(memories.load_memories(self.folder), [])
        self.assertFalse(self.folder.exists())
        entry = memories.add_memory(self.folder, "  Préfère des exemples courts.  ")
        self.assertRegex(entry["id"], r"^[0-9a-f]{16}$")
        self.assertEqual(entry["text"], "Préfère des exemples courts.")
        self.assertEqual(memories.load_memories(self.folder), [entry])

    def test_two_profiles_keep_separate_memories(self):
        other = self.base / "profile-b" / "Spectre Studio" / "memory"
        first = memories.add_memory(self.folder, "First preference")
        self.assertEqual(memories.load_memories(other), [])
        second = memories.add_memory(other, "Second preference")
        self.assertEqual(memories.load_memories(self.folder), [first])
        self.assertEqual(memories.load_memories(other), [second])

    def test_edit_keeps_id_and_delete_removes_only_the_selected_entry(self):
        first = memories.add_memory(self.folder, "Original")
        second = memories.add_memory(self.folder, "Another memory")
        edited = memories.edit_memory(self.folder, first["id"], "  Updated  ")
        self.assertEqual(edited["id"], first["id"])
        self.assertEqual(edited["text"], "Updated")
        self.assertEqual(memories.load_memories(self.folder), [edited, second])
        memories.delete_memory(self.folder, first["id"])
        self.assertEqual(memories.load_memories(self.folder), [second])

    def test_invalid_text_leaves_storage_unchanged(self):
        entry = memories.add_memory(self.folder, "Keep this")
        for text in ("", "   ", "x" * 501, None):
            with self.subTest(text=text):
                with self.assertRaises(memories.MemoryProblem):
                    memories.add_memory(self.folder, text)
                with self.assertRaises(memories.MemoryProblem):
                    memories.edit_memory(self.folder, entry["id"], text)
        self.assertEqual(memories.load_memories(self.folder), [entry])

    def test_bad_or_missing_id_leaves_storage_unchanged(self):
        entry = memories.add_memory(self.folder, "Keep this")
        missing = "0" * 16 if entry["id"] != "0" * 16 else "1" * 16
        for memory_id in ("../memories.json", missing):
            with self.subTest(memory_id=memory_id):
                with self.assertRaises(memories.MemoryProblem):
                    memories.edit_memory(self.folder, memory_id, "Changed")
                with self.assertRaises(memories.MemoryProblem):
                    memories.delete_memory(self.folder, memory_id)
        self.assertEqual(memories.load_memories(self.folder), [entry])

    def test_damaged_or_invalid_file_is_preserved(self):
        self.folder.mkdir(parents=True)
        for contents in ("{truncated", '[{"id":"bad","text":"Example"}]'):
            with self.subTest(contents=contents):
                self.path.write_text(contents, encoding="utf-8")
                with self.assertRaises(memories.MemoryProblem):
                    memories.load_memories(self.folder)
                with self.assertRaises(memories.MemoryProblem):
                    memories.add_memory(self.folder, "New memory")
                self.assertEqual(self.path.read_text(encoding="utf-8"), contents)

    def test_failed_replace_preserves_the_previous_file(self):
        entry = memories.add_memory(self.folder, "Keep this")
        original = self.path.read_bytes()
        with patch("memories.os.replace", side_effect=OSError("Disk write failed")):
            with self.assertRaises(memories.MemoryProblem):
                memories.edit_memory(self.folder, entry["id"], "Changed")
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.folder.iterdir()), [self.path])

    def test_concurrent_additions_do_not_overwrite_each_other(self):
        texts = [f"Preference {index}" for index in range(8)]
        with ThreadPoolExecutor(max_workers=4) as pool:
            entries = list(pool.map(lambda text: memories.add_memory(self.folder, text), texts))
        self.assertCountEqual(memories.load_memories(self.folder), entries)
