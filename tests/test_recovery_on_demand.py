"""Page recovery runs only when asked for (pre-merge fix, batch C, 2026-12-04).

Run from the project folder:  python -m unittest discover -s tests -v
Update index never renders and OCRs skipped pages by itself, so it isn't slowed by them. Documents'
Retry asks for one file, and only that file is recovered. Temporary folders and made-up files only:
read_pdf is replaced, so no real PDF is read and nothing is rendered.
"""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ingest  # noqa: E402


class RecoveryOnDemand(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.notes = Path(folder.name) / "notes"
        for name in ("Course A/one.pdf", "Course A/two.pdf"):
            (self.notes / name).parent.mkdir(parents=True, exist_ok=True)
            (self.notes / name).write_bytes(b"%PDF-1.4 made-up")
        self.calls = []

        def read_pdf(path, **options):
            self.calls.append((path.name, options["recover"], options["force"]))
            return [(1, "A page of made-up text.")], [], [], {}
        patch = mock.patch.object(ingest, "read_pdf", read_pdf)
        patch.start()
        self.addCleanup(patch.stop)

    def test_update_index_recovers_nothing_by_itself(self):
        ingest.load_chunks(self.notes)
        self.assertEqual(sorted(self.calls), [("one.pdf", False, False), ("two.pdf", False, False)])

    def test_retry_recovers_only_the_chosen_file(self):
        ingest.load_chunks(self.notes, retry_path="Course A/two.pdf")
        self.assertEqual(sorted(self.calls), [("one.pdf", False, False), ("two.pdf", True, True)])


if __name__ == "__main__":
    unittest.main()
