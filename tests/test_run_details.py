"""Run details for Chat's run inspector (redesign D2, approved 2026-12-12).

Run from the project folder:  python -m unittest discover -s tests -v
Each source says how it was found: by meaning, by exact words (keywords) or both. Timing adds the time
to the first word and the writing speed, and token use when the backend reports it. Everything is
faked: no index, embedding model or LM Studio is touched.
"""

import io
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import study_chat  # noqa: E402


class FakeCollection:
    """Meaning search: the question finds a and b, the ask part finds b."""
    def __init__(self):
        self.calls = 0

    def query(self, **_):
        self.calls += 1
        return {"ids": [["a", "b"] if self.calls == 1 else ["b"]]}

    def get(self, ids, include):
        return {"ids": ids, "documents": [f"text of {entry}" for entry in ids]}


class FakeVector:
    def tolist(self):
        return [0.0]


class MatchType(unittest.TestCase):
    def setUp(self):
        rows = {"ids": ["a", "b", "c"], "words": {0: {}, 1: {}, 2: {}},
                "metadatas": [{"source": f"Made Up/{n}.md", "course": "Made Up"} for n in "abc"]}
        model = SimpleNamespace(encode=lambda *args, **kwargs: FakeVector())
        for name, value in (("index_collection", FakeCollection), ("index_rows", lambda: rows),
                            ("embedding_model", lambda: model), ("course_keywords", lambda course: None),
                            ("scope_positions", lambda courses, sources=(): [0, 1, 2]),
                            ("passages_with", lambda word, searched, courses: set()),
                            ("keyword_ranking", lambda query, positions, courses: [1, 2])):   # b, c
            patch = mock.patch.object(study_chat, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_each_passage_says_how_it_was_found(self):
        scope = SimpleNamespace(where=None, courses=["Made Up"], sources=())
        found = study_chat.search_passages("a made-up question", scope, 3)
        matches = {metadata["source"]: metadata["match"] for metadata, _ in found}
        self.assertEqual(matches, {"Made Up/a.md": "meaning", "Made Up/b.md": "both", "Made Up/c.md": "keywords"})

    def test_the_index_rows_are_not_changed(self):
        scope = SimpleNamespace(where=None, courses=["Made Up"], sources=())
        study_chat.search_passages("a made-up question", scope, 3)
        self.assertNotIn("match", study_chat.index_rows()["metadatas"][0])

    def test_citations_keep_the_match_type(self):
        source = study_chat.citation_source({"source": "Made Up/b.md", "match": "both"}, "text")
        self.assertEqual(source["match"], "both")
        self.assertNotIn("match", study_chat.citation_source({"source": "Made Up/b.md"}, "text"))


def stream(*chunks):
    lines = [f"data: {json.dumps(chunk)}\n".encode() for chunk in chunks] + [b"data: [DONE]\n"]
    return io.BytesIO(b"".join(lines))


class StreamFacts(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.clock = iter([10.0, 11.5, 12.0, 12.5, 13.0, 13.5, 14.0, 14.5])
        for name, value in (("BACKEND", SimpleNamespace(chat_url="http://127.0.0.1:1/v1/chat/completions", name="Fake")),):
            patch = mock.patch.object(study_chat, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def run_stream(self, *chunks):
        def urlopen(request, timeout=None):
            self.sent.append(json.loads(request.data))
            return stream(*chunks)
        stats = {}
        with mock.patch.object(study_chat, "urlopen", urlopen), \
                mock.patch.object(study_chat.time, "monotonic", lambda: next(self.clock)):
            study_chat.stream_completion({"model": "m", "stream": True, "messages": []}, 9.0, 0, stats=stats)
        return stats

    def test_the_backend_is_asked_to_report_token_use(self):
        self.run_stream({"choices": [{"delta": {"content": "Hi"}}]})
        self.assertEqual(self.sent[0].get("stream_options"), {"include_usage": True})

    def test_the_first_word_time_and_reported_use_are_kept(self):
        stats = self.run_stream({"choices": [{"delta": {"reasoning_content": "hmm"}}]},
                                {"choices": [{"delta": {"content": "Hi"}}]},
                                {"choices": [], "usage": {"prompt_tokens": 900, "completion_tokens": 40,
                                                          "total_tokens": 940}})
        # Clock reads: 10.0 setup, 11.5 after the reasoning piece, 12.0 at the first answer text (start 9.0).
        self.assertEqual(stats["first_word"], 3.0)
        self.assertEqual(stats["usage"], {"prompt": 900, "answer": 40, "total": 940})

    def test_nothing_is_made_up_when_use_is_not_reported(self):
        stats = self.run_stream({"choices": [{"delta": {"content": "Hi"}}]})
        self.assertNotIn("usage", stats)


class AnswerTiming(unittest.TestCase):
    def test_timing_has_first_word_speed_and_use(self):
        def generate(model, messages, *, label="", tools=None, context=None, stats=None):
            stats.update(first_word=2.0, usage={"prompt": 900, "answer": 120, "total": 1020})
            return "See [1].", "", []
        model = {"id": "m", "instance": "m", "name": "Made Up 8B", "tools": True, "vision": False}
        scope = SimpleNamespace(label="Made Up", files=[])
        clock = iter([0.0, 0.0, 1.0, 1.0, 1.0, 7.0])
        with mock.patch.object(study_chat, "answer_model", lambda *a, **k: model), \
                mock.patch.object(study_chat, "scope_files", lambda data: ([], [])), \
                mock.patch.object(study_chat, "prepare_question",
                                  lambda *a, **k: (scope, [{"name": "Made Up/a.md", "text": "x"}], [])), \
                mock.patch.object(study_chat, "generate_answer", generate), \
                mock.patch.object(study_chat.time, "monotonic", lambda: next(clock)):
            timing = study_chat.answer_question({"mode": "explain", "question": "What?"})["timing"]
        self.assertEqual(timing["first_word"], 2.0)
        self.assertEqual(timing["tokens_per_second"], 30.0)   # 120 answer tokens over the 4 s after the first word
        self.assertEqual(timing["usage"], {"prompt": 900, "answer": 120, "total": 1020})


class CodeAnswerTiming(unittest.TestCase):
    """Code answers record the same timing as Chat, for the Code page's run inspector (D5)."""
    def test_code_answers_have_timing_and_it_is_saved(self):
        def generate(model, messages, *, label="", tools=None, context=None, stats=None):
            stats.update(first_word=1.0, usage={"prompt": 500, "answer": 60, "total": 560})
            return "A made-up answer.", "", []
        model = {"id": "m", "instance": "m", "name": "Made Up 8B", "tools": True, "vision": False}
        saved = {}
        clock = iter([10.0, 13.0])
        with mock.patch.object(study_chat, "answer_model", lambda *a, **k: model), \
                mock.patch.object(study_chat, "generate_answer", generate), \
                mock.patch.object(study_chat, "save_code_turn",
                                  lambda chat, asked, reply, **k: saved.update(reply) or {}), \
                mock.patch.object(study_chat.time, "monotonic", lambda: next(clock)):
            timing = study_chat.answer_code_question({"question": "What does len([]) return?"})["timing"]
        self.assertEqual(timing, {"answer": 3.0, "first_word": 1.0, "tokens_per_second": 30.0,
                                  "usage": {"prompt": 500, "answer": 60, "total": 560}})
        self.assertEqual(saved["timing"], timing)

    def test_nothing_is_made_up_when_use_is_not_reported(self):
        def generate(model, messages, *, label="", tools=None, context=None, stats=None):
            return "A made-up answer.", "", []
        model = {"id": "m", "instance": "m", "name": "Made Up 8B", "tools": True, "vision": False}
        clock = iter([10.0, 12.5])
        with mock.patch.object(study_chat, "answer_model", lambda *a, **k: model), \
                mock.patch.object(study_chat, "generate_answer", generate), \
                mock.patch.object(study_chat, "save_code_turn", lambda *a, **k: {}), \
                mock.patch.object(study_chat.time, "monotonic", lambda: next(clock)):
            timing = study_chat.answer_code_question({"question": "Why?"})["timing"]
        self.assertEqual(timing, {"answer": 2.5})


if __name__ == "__main__":
    unittest.main()
