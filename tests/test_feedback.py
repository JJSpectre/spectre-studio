"""Learning from your ratings (user, 2026-12-14): thumbs up and down on answers, kept in the Windows profile.

Made-up questions and answers in a temporary profile folder; nothing touches the real notes, index, chats or ratings.
"""
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import feedback
import study_chat
from test_workspace_routes import RouteCase

NOW = datetime(2026, 12, 14, 9, 0)


def rating(key, model="qwen-27b", good=True, role="chat", page="chat", reason=None, name=None):
    return {"key": key, "model": model, "name": name or model.upper(), "role": role, "page": page,
            "question": "What is a p-value?", "answer": "The probability of data at least this extreme…",
            "rating": "good" if good else "bad", "reason": reason}


class FeedbackCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.profile = Path(temp.name)
        local = patch.dict("os.environ", {"LOCALAPPDATA": str(self.profile)})
        local.start()
        self.addCleanup(local.stop)

    def rate_many(self, model, good, bad, role="chat", start=0, when=NOW):
        for number in range(good + bad):
            feedback.rate(rating(f"{model}-{start + number}", model, number < good, role), now=when)


class Rate(FeedbackCase):
    def test_reading_never_creates_the_store(self):
        self.assertEqual(feedback.summary({}, now=NOW), {"totals": {"count": 0, "good": 0, "bad": 0}, "roles": {}})
        self.assertEqual(feedback.export(), "")
        self.assertFalse((self.profile / "Spectre Studio").exists())

    def test_a_rating_is_saved_outside_the_project(self):
        saved = feedback.rate(rating("a1"), now=NOW)
        self.assertEqual(saved, {"rating": "good", "reason": None})
        self.assertTrue((self.profile / "Spectre Studio" / "feedback" / "ratings.sqlite3").is_file())
        self.assertEqual(feedback.summary({}, now=NOW)["totals"], {"count": 1, "good": 1, "bad": 0})

    def test_rating_the_same_answer_again_replaces_it_and_none_takes_it_back(self):
        feedback.rate(rating("a1"), now=NOW)
        feedback.rate(rating("a1", good=False, reason="Too long"), now=NOW)
        self.assertEqual(feedback.summary({}, now=NOW)["totals"], {"count": 1, "good": 0, "bad": 1})
        gone = feedback.rate({**rating("a1"), "rating": None}, now=NOW)
        self.assertEqual(gone, {"rating": None, "reason": None})
        self.assertEqual(feedback.summary({}, now=NOW)["totals"], {"count": 0, "good": 0, "bad": 0})

    def test_a_reason_goes_only_with_a_thumbs_down(self):
        self.assertEqual(feedback.rate(rating("a1", good=False, reason="Not from my notes"), now=NOW)["reason"],
                         "Not from my notes")
        self.assertIsNone(feedback.rate(rating("a2", reason="Too long"), now=NOW)["reason"])

    def test_bad_ratings_are_refused_with_a_message(self):
        for change in ({"key": ""}, {"key": 5}, {"rating": "meh"}, {"role": "planner"}, {"role": "x"},
                       {"page": "mail"}, {"model": ""}, {"question": 4}, {"answer": "x" * 200_001},
                       {"reason": "Because"}, {"rating": "bad", "reason": "Because"}):
            with self.subTest(change=change):
                with self.assertRaises(feedback.FeedbackProblem) as caught:
                    feedback.rate({**rating("a1"), **change}, now=NOW)
                self.assertTrue(str(caught.exception))


class Summary(FeedbackCase):
    def test_each_role_counts_its_models_in_the_last_30_days(self):
        self.rate_many("qwen-27b", 3, 1)
        self.rate_many("inkling", 1, 1, start=10)
        self.rate_many("inkling", 2, 0, role="code", start=20)
        self.rate_many("old", 4, 0, start=30, when=NOW - timedelta(days=31))
        found = feedback.summary({}, now=NOW)
        self.assertEqual(found["totals"], {"count": 12, "good": 10, "bad": 2})
        chat = found["roles"]["chat"]
        self.assertEqual(chat["count"], 6)
        self.assertEqual([(m["model"], m["good"], m["bad"], m["score"]) for m in chat["models"]],
                         [("qwen-27b", 3, 1, 75), ("inkling", 1, 1, 50)])
        self.assertEqual(chat["models"][0]["name"], "QWEN-27B")
        self.assertEqual(found["roles"]["code"]["count"], 2)
        self.assertNotIn("image", found["roles"])

    def test_it_suggests_a_clearly_better_model_after_ten_ratings(self):
        self.rate_many("inkling", 3, 3)
        self.rate_many("qwen-27b", 5, 1, start=10)
        found = feedback.summary({"chat": ["inkling", "qwen-27b"]}, now=NOW)
        self.assertEqual(found["roles"]["chat"]["suggest"], {"model": "qwen-27b", "name": "QWEN-27B", "answers": 12})

    def test_no_suggestion_too_early_when_close_or_when_already_first(self):
        self.rate_many("inkling", 2, 2)
        self.rate_many("qwen-27b", 5, 0, start=10)
        self.assertIsNone(feedback.summary({"chat": ["inkling", "qwen-27b"]}, now=NOW)["roles"]["chat"]["suggest"])
        self.rate_many("inkling", 3, 1, start=20)   # inkling 5 of 8 (63%), qwen 5 of 5 (100%), 13 ratings
        self.assertIsNotNone(feedback.summary({"chat": ["inkling", "qwen-27b"]}, now=NOW)["roles"]["chat"]["suggest"])
        self.assertIsNone(feedback.summary({"chat": ["qwen-27b", "inkling"]}, now=NOW)["roles"]["chat"]["suggest"])
        self.rate_many("qwen-27b", 0, 2, start=40)  # qwen 5 of 7 (71%): less than 20 points better
        self.assertIsNone(feedback.summary({"chat": ["inkling", "qwen-27b"]}, now=NOW)["roles"]["chat"]["suggest"])

    def test_only_models_in_the_preferred_order_are_suggested(self):
        self.rate_many("inkling", 3, 3)
        self.rate_many("qwen-27b", 6, 0, start=10)
        self.assertIsNone(feedback.summary({"chat": ["inkling"]}, now=NOW)["roles"]["chat"]["suggest"])
        self.assertIsNone(feedback.summary({}, now=NOW)["roles"]["chat"]["suggest"])

    def test_not_now_hides_the_suggestion_until_ten_more_ratings(self):
        self.rate_many("inkling", 3, 3)
        self.rate_many("qwen-27b", 5, 1, start=10)
        preferred = {"chat": ["inkling", "qwen-27b"]}
        feedback.not_now("chat")
        self.assertIsNone(feedback.summary(preferred, now=NOW)["roles"]["chat"]["suggest"])
        self.rate_many("qwen-27b", 9, 0, start=20)
        self.assertIsNone(feedback.summary(preferred, now=NOW)["roles"]["chat"]["suggest"])
        self.rate_many("qwen-27b", 1, 0, start=40)
        self.assertIsNotNone(feedback.summary(preferred, now=NOW)["roles"]["chat"]["suggest"])
        with self.assertRaises(feedback.FeedbackProblem):
            feedback.not_now("planner")


class ExportAndClear(FeedbackCase):
    def test_export_gives_one_json_line_per_rating(self):
        feedback.rate(rating("a1"), now=NOW)
        feedback.rate(rating("a2", good=False, reason="Wrong", page="code", role="code"), now=NOW)
        lines = feedback.export().splitlines()
        self.assertEqual(len(lines), 2)
        first, second = (json.loads(line) for line in lines)
        self.assertEqual(set(first), {"question", "answer", "rating", "reason", "model", "role", "page", "created"})
        self.assertEqual((first["rating"], second["rating"], second["reason"], second["page"]),
                         ("good", "bad", "Wrong", "code"))

    def test_clear_removes_every_rating(self):
        self.rate_many("qwen-27b", 2, 1)
        feedback.not_now("chat")
        self.assertEqual(feedback.clear(), {"count": 0, "good": 0, "bad": 0})
        self.assertEqual(feedback.export(), "")
        self.assertEqual(feedback.summary({}, now=NOW)["roles"], {})


class Routes(RouteCase):
    def setUp(self):
        super().setUp()
        local = patch.dict("os.environ", {"LOCALAPPDATA": str(self.root / "local-app-data")})
        local.start()
        self.addCleanup(local.stop)

    def test_rate_not_now_export_and_clear_through_the_page_routes(self):
        sent = self.post("/api/rate", rating("a1", good=False, reason="Wrong"))
        self.assertEqual(sent["status"], 200, sent)
        self.assertEqual(sent["value"], {"rating": "bad", "reason": "Wrong"})
        listed = self.post("/api/ratings", {})
        self.assertEqual(listed["value"]["totals"], {"count": 1, "good": 0, "bad": 1})
        hidden = self.post("/api/ratings-not-now", {"role": "chat"})
        self.assertEqual(hidden["status"], 200, hidden)
        exported = self.post("/api/ratings-export", {})
        self.assertEqual(exported["value"]["count"], 1)
        self.assertEqual(json.loads(exported["value"]["jsonl"])["reason"], "Wrong")
        cleared = self.post("/api/ratings-clear", {})
        self.assertEqual(cleared["value"]["totals"], {"count": 0, "good": 0, "bad": 0})

    def test_bad_ratings_get_a_message(self):
        sent = self.post("/api/rate", {**rating("a1"), "rating": "meh"})
        self.assertEqual(sent["status"], 400, sent)
        self.assertTrue(sent["value"]["error"])

    def test_the_engine_status_carries_the_ratings(self):
        self.post("/api/rate", rating("a1"))
        with patch.object(study_chat, "engine_models", return_value=([], {})), \
             patch.object(study_chat, "model_memory", return_value=None):
            status = study_chat.engine_status()
        self.assertEqual(status["ratings"]["totals"]["count"], 1)


class AnswersSayWhatToRate(unittest.TestCase):
    """Each answer route says which model and role answered, so the page can rate it."""

    def test_the_code_page_can_think_harder(self):
        settings = {"roles": {"hard": "big-model"}}
        with patch.object(study_chat, "load_engine_settings", return_value=settings):
            self.assertEqual(study_chat.code_role({"harder": True}), "hard")
            self.assertEqual(study_chat.code_role({}), "code")
        with patch.object(study_chat, "load_engine_settings", return_value={"roles": {"hard": None}}):
            self.assertEqual(study_chat.code_role({"harder": True}), "code")   # no Hard questions model: Code's

    def test_rate_info_names_the_model_and_role(self):
        self.assertEqual(study_chat.rate_info({"id": "qwen-27b", "name": "Qwen 27B", "role": "hard"}),
                         {"model": "qwen-27b", "name": "Qwen 27B", "role": "hard"})
        self.assertIsNone(study_chat.rate_info({"name": "Qwen 27B"}))                     # no id: nothing to rate
        self.assertIsNone(study_chat.rate_info({"id": "q", "name": "Q", "role": "planner"}))


if __name__ == "__main__":
    unittest.main()
