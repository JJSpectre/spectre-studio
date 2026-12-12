"""Open cited page works on a fresh answer, without reopening the chat (bug fix, 2026-12-06).

Run from the project folder:  python -m unittest discover -s tests -v
The page links a fresh answer's citations with {chat, turn, citation}, where turn is the saved
chat's question count minus one. The saved-chat summary returned with the answer must therefore
say how many questions the chat has. Saved chats go to a temporary folder; the viewer window and
the page lookup are faked. Nothing talks to LM Studio.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import study_chat  # noqa: E402


def fake_answer(name):
    def answer_question(data):
        return {"answer": "See [1].", "reasoning": "", "tools": [], "model": "Fake 8B", "timing": {},
                "sources": [{"name": name, "text": "A made-up passage."}],
                "searched": {"label": "Made Up", "files": []}}
    return answer_question


class FreshAnswerCitations(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="spectre-cited-test-")
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        self.pdf = folder / "made-up.pdf"
        self.pdf.write_bytes(b"%PDF-1.4 made up")
        self.opened = []
        for patch in (mock.patch.object(study_chat, "CHATS", folder / "saved_chats"),
                      mock.patch.object(study_chat, "OPEN_PDF_WINDOW", lambda url, release: self.opened.append(url)),
                      mock.patch.object(study_chat, "resolve_cited_page", lambda source: (self.pdf, 3, 3, None))):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(study_chat.PDF_VIEWS.clear)

    def ask(self, name, chat=None):
        with mock.patch.object(study_chat, "answer_question", fake_answer(name)):
            return study_chat.ask({"mode": "explain", "question": "What is it?", "chat": chat,
                                   "chat_meta": {"library": {"id": "made-up", "name": "Made Up"},
                                                 "scope": {"id": "course:Made Up", "label": "Made Up"}}})

    def page_request(self, result, citation=1):
        """What the page sends for "Open cited page" on a fresh answer (citationTurn in study_chat.html).

        In the page, a missing count gives undefined - 1 = NaN, which JSON sends as null.
        """
        chat = result["chat"]
        turn = chat["questions"] - 1 if isinstance(chat.get("questions"), int) else None
        return json.loads(json.dumps({"chat": chat["id"], "turn": turn, "citation": citation}))

    def opened_view(self):
        self.assertEqual(len(self.opened), 1, "no viewer window was opened")
        return next(iter(study_chat.PDF_VIEWS.values()))

    def test_a_fresh_answer_says_which_turn_it_is(self):
        first = self.ask("Made Up/a.pdf (PDF page 3)")
        self.assertEqual(first["chat"].get("questions"), 1)
        second = self.ask("Made Up/b.pdf (PDF page 3)", chat=first["chat"]["id"])
        self.assertEqual(second["chat"].get("questions"), 2)

    def test_open_cited_page_works_on_a_fresh_answer(self):
        result = self.ask("Made Up/a.pdf (PDF page 3)")
        study_chat.open_cited_page(self.page_request(result))
        view = self.opened_view()
        self.assertEqual((view["path"], view["citation"], view["start"]), ("Made Up/a.pdf", 1, 3))

    def test_a_follow_up_opens_its_own_citation_not_the_first_answers(self):
        first = self.ask("Made Up/a.pdf (PDF page 3)")
        second = self.ask("Made Up/b.pdf (PDF page 3)", chat=first["chat"]["id"])
        study_chat.open_cited_page(self.page_request(second))
        self.assertEqual(self.opened_view()["path"], "Made Up/b.pdf")


class ViewerStaysOpen(FreshAnswerCitations):
    """Pre-merge fix (batch C, 2026-12-04): a cited page window keeps working while it's open."""

    def setUp(self):
        super().setUp()
        self.releases = []
        patch = mock.patch.object(study_chat, "OPEN_PDF_WINDOW",
                                  lambda url, release: (self.opened.append(url), self.releases.append(release)))
        patch.start()
        self.addCleanup(patch.stop)

    def serve(self, url):
        handler = study_chat.Handler.__new__(study_chat.Handler)
        sent = {}
        handler.reply = lambda status, value, as_html=False: sent.update(status=status)
        handler.send = lambda status, body, content_type, csp=None: sent.update(status=status)
        kind, identifier = url.rsplit("/", 2)[-2:]
        handler.serve_cited_pdf(kind.removeprefix("pdf-"), identifier)
        return sent["status"]

    def test_an_open_window_keeps_its_page_past_the_time_limit(self):
        result = self.ask("Made Up/a.pdf (PDF page 3)")
        study_chat.open_cited_page(self.page_request(result))
        later = study_chat.time.monotonic() + study_chat.PDF_VIEW_TTL + 60
        with mock.patch.object(study_chat.time, "monotonic", lambda: later):
            self.assertEqual(self.serve(self.opened[0]), 200)
            study_chat.open_cited_page(self.page_request(result))   # clearing old views keeps open ones
            self.assertEqual(len(study_chat.PDF_VIEWS), 2)
        self.releases[0]()   # the window closed
        self.assertEqual(self.serve(self.opened[0]), 404)


if __name__ == "__main__":
    unittest.main()
