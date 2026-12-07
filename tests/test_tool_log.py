"""What the desktop log may contain (Code page step C3).

Run from the project folder:  python -m unittest discover -s tests -v
study_app.pyw sends everything printed to study-chat-desktop.log. These tests capture what an
answer prints and check that no workspace file text and no note passage text is in it. A fake
model, made-up files in a temporary folder and made-up passages; nothing talks to LM Studio.
"""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.error import URLError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import study_chat  # noqa: E402

FILE_MARKER = "FILE-CONTENT-MARKER-7f3a"
NOTE_MARKER = "NOTE-PASSAGE-MARKER-91c2"


def call(number, name, args):
    return {"id": f"c{number}", "name": name, "arguments": json.dumps(args)}


class Scripted:
    """Stands in for stream_completion: one list of tool calls per round, then a final answer."""

    def __init__(self, *rounds):
        self.rounds, self.payloads = list(rounds), []

    def __call__(self, payload, started, tokens):
        self.payloads.append(json.loads(json.dumps(payload)))
        calls = self.rounds.pop(0) if self.rounds else []
        return ("" if calls else "Done [1]."), "", calls, ("tool_calls" if calls else "stop"), tokens + 5

    def tool_text(self):
        return " ".join(message["content"] for message in self.payloads[-1]["messages"] if message["role"] == "tool")


def refuse(request, timeout=None):
    raise URLError(ConnectionRefusedError("no request leaves this test"))


class AgentTurnsLogNoFileText(unittest.TestCase):
    """A guard: Agent's tool calls have never been logged. This keeps it that way."""

    def test_reading_a_workspace_file_logs_none_of_its_text(self):
        with tempfile.TemporaryDirectory(prefix="spectre-log-test-") as name:
            folder = Path(name).resolve()
            (folder / "README.md").write_text(f"Project notes {FILE_MARKER}\n", encoding="utf-8")
            model = Scripted([call(1, "list_workspace", {"path": "."})],
                             [call(2, "read_workspace", {"path": "README.md", "start_line": 1, "end_line": 1})])
            chosen = {"id": "maker/fake-8b", "name": "Fake 8B", "instance": "maker/fake-8b:1", "role": "code",
                      "vision": False, "tools": True}
            printed = io.StringIO()
            with mock.patch.object(study_chat, "ACTIVE_WORKSPACE", ("test-id", folder, folder.lstat())), \
                    mock.patch.object(study_chat, "answer_model", lambda *args, **options: chosen), \
                    mock.patch.object(study_chat, "urlopen", refuse), \
                    mock.patch.object(study_chat, "stream_completion", model), redirect_stdout(printed):
                study_chat.answer_workspace_question({"mode": "agent", "workspace_id": "test-id",
                                                      "question": "What is this project?"})
        self.assertIn(FILE_MARKER, model.tool_text(), "the model should have read the file")
        self.assertNotIn(FILE_MARKER, printed.getvalue())


class SolveLogsNoNotePassages(unittest.TestCase):
    def setUp(self):
        def passages(query, scope, count, ask=None, skip=()):
            if any(NOTE_MARKER in text for text in skip):
                return []
            return [({"source": "Made Up/notes.txt", "course": "Made Up"}, f"A one-proportion interval {NOTE_MARKER}")]
        for patch in (mock.patch.object(study_chat, "search_passages", passages),
                      mock.patch.object(study_chat, "urlopen", refuse)):
            patch.start()
            self.addCleanup(patch.stop)

    def solve(self, model):
        printed = io.StringIO()
        tools = {"scope": SimpleNamespace(), "sources": [], "searches": 0}
        with mock.patch.object(study_chat, "stream_completion", model), redirect_stdout(printed):
            study_chat.generate_answer("made-up", [{"role": "user", "content": "Solve it."}], label="Fake", tools=tools)
        return printed.getvalue()

    def test_search_notes_logs_the_query_and_a_count_not_the_passages(self):
        model = Scripted([call(1, "search_notes", {"query": "one proportion interval"})])
        printed = self.solve(model)
        self.assertIn(NOTE_MARKER, model.tool_text(), "the model should have received the passage")
        self.assertNotIn(NOTE_MARKER, printed)
        self.assertIn("one proportion interval", printed)
        self.assertIn("1 new passage", printed)

    def test_a_repeated_search_logs_no_passages_either(self):
        query = {"query": "one proportion interval"}
        model = Scripted([call(1, "search_notes", query)], [call(2, "search_notes", query)])
        printed = self.solve(model)
        self.assertNotIn(NOTE_MARKER, printed)
        self.assertIn("0 new passages", printed)

    def test_other_tools_still_log_their_results(self):
        printed = self.solve(Scripted([call(1, "calculate", {"expression": "2+2"})]))
        self.assertIn("calculate(2+2) -> ", printed)
        self.assertIn("4", printed.split("calculate(2+2) -> ", 1)[1])


if __name__ == "__main__":
    unittest.main()
