"""The Settings page (user, 2026-12-25): saved choices, what's saved on this PC, and deleting lessons and quizzes.

Everything is in a temporary profile folder with made-up data; the real settings, lessons, quizzes and chats are
never read or changed.
"""
import json
import unittest
from unittest.mock import patch

import app_settings
import feedback
import learn
import quiz
import study_chat
from test_workspace_routes import RouteCase

INFO = {"library": "fall", "scope": "course:STAT-1212", "label": "STAT-1212", "files": None, "model": "Fake 8B"}
STEP = {"parts": [], "flow": [], "key": "", "example": "", "mistake": ""}
QUESTION = {"question": "Why?", "choices": ["a", "b", "c", "d"], "answer": 0, "why": "", "quote": "q", "source": {"name": "x.md"}}


class SettingsCase(RouteCase):
    def setUp(self):
        super().setUp()
        self.profile = self.root / "local-app-data" / "Spectre Studio"
        patch.dict("os.environ", {"LOCALAPPDATA": str(self.root / "local-app-data")}).start()
        patch.object(study_chat, "GENERAL_HISTORY", self.root / "general_history").start()
        self.addCleanup(patch.stopall)
        self.file = self.profile / "settings" / "settings.json"

    def lesson(self, title):
        return learn.create({**INFO, "title": title}, ["One", "Two", "Three"], STEP)["id"]

    def quiz(self, title):
        return quiz.create({**INFO, "title": title, "reveal": "each", "questions": [QUESTION]})


class Choices(SettingsCase):
    def test_a_choice_is_saved_and_the_others_stay(self):
        self.assertEqual(self.post("/api/settings")["value"], {**app_settings.DEFAULTS, "damaged": False})
        self.assertFalse(self.profile.exists())   # reading makes nothing
        self.post("/api/settings", {"text": "large"})
        sent = self.post("/api/settings", {"quiz_size": 20, "calm": True})
        self.assertEqual(sent["status"], 200, sent)
        self.assertEqual(app_settings.load(), {**app_settings.DEFAULTS, "damaged": False, "text": "large",
                                               "quiz_size": 20, "calm": True})
        self.assertEqual([path.name for path in self.file.parent.iterdir()], ["settings.json"])

    def test_a_choice_that_is_not_offered_is_refused_and_changes_nothing(self):
        self.post("/api/settings", {"text": "small"})
        for changes in ({"text": "huge"}, {"quiz_size": "10"}, {"lesson_size": True}, {"calm": 1}, {"start": "x"},
                        {"last_page": "../x"}, {"scope": 3}, {"scope": "x" * 301}, {"scope": "Biology"}, {"other": 1},
                        {"text": "large", "calm": None}):
            with self.subTest(changes=changes):
                self.assertEqual(self.post("/api/settings", changes)["status"], 400)
        self.assertEqual(app_settings.load()["text"], "small")

    def test_a_damaged_file_means_the_usual_choices_and_is_said(self):
        self.file.parent.mkdir(parents=True)
        for text in ("{not json", "[]", "\xff"):
            self.file.write_text(text, encoding="latin-1")
            self.assertEqual(app_settings.load(), {**app_settings.DEFAULTS, "damaged": True})
        self.file.write_text(json.dumps({"text": "huge", "calm": True}), encoding="utf-8")
        self.assertEqual(app_settings.load(), {**app_settings.DEFAULTS, "damaged": False, "calm": True})

    def test_the_page_opens_with_the_saved_choices(self):
        self.post("/api/settings", {"text": "large", "scope": "course:</script>"})
        page = study_chat.app_page()
        self.assertNotIn("__SETTINGS__", page)
        self.assertNotIn("course:</script>", page)
        saved = page.split('id="savedSettings">')[1].split("</script>")[0]
        self.assertEqual(json.loads(saved), app_settings.load())

    def test_the_starting_course_is_the_chosen_one_while_it_exists(self):
        last = self.root / "last_course.txt"
        last.write_text("Biology", encoding="utf-8")
        with patch.object(study_chat, "LAST_COURSE", last):
            self.assertEqual(study_chat.default_scope(["Biology", "History"]), "course:Biology")
            self.post("/api/settings", {"scope": "course:History"})
            self.assertEqual(study_chat.default_scope(["Biology", "History"]), "course:History")
            self.assertEqual(study_chat.default_scope(["Biology"]), "course:Biology")
            self.post("/api/settings", {"scope": "library:all"})
            self.assertEqual(study_chat.default_scope(["Biology"]), "library:all")


class YourData(SettingsCase):
    def test_what_is_saved_is_counted_without_making_anything(self):
        empty = self.post("/api/saved-data")["value"]
        self.assertEqual({name: (item["count"], item["bytes"]) for name, item in empty.items()},
                         dict.fromkeys(("chats", "lessons", "quizzes", "memories", "ratings"), (0, 0)))
        self.assertFalse(self.profile.exists())
        self.lesson("Cells")
        made = self.quiz("Cells")
        quiz.finish(made["attempt"])
        study_chat.memories.add_memory(study_chat.memories.profile_folder(), "I like short answers.")
        found = self.post("/api/saved-data")["value"]
        self.assertEqual((found["lessons"]["count"], found["quizzes"]["count"], found["quizzes"]["tries"],
                          found["memories"]["count"]), (1, 1, 1, 1))
        self.assertGreater(found["lessons"]["bytes"], 0)

    def test_one_store_that_cannot_be_read_does_not_hide_the_others(self):
        self.lesson("Cells")
        with patch.object(feedback, "summary", side_effect=feedback.FeedbackProblem("The ratings couldn't be read.")):
            found = self.post("/api/saved-data")["value"]
        self.assertEqual((found["ratings"], found["lessons"]["count"]), ({"error": "The ratings couldn't be read."}, 1))

    def test_only_the_chosen_lessons_are_deleted(self):
        kept, gone = self.lesson("Cells"), self.lesson("Genes")
        sent = self.post("/api/lesson-delete", {"ids": [gone, "missing"]})
        self.assertEqual([item["id"] for item in sent["value"]["lessons"]], [kept])
        self.assertEqual(self.post("/api/lesson", {"lesson": gone})["status"], 400)

    def test_deleting_a_quiz_removes_its_tries_and_scores(self):
        kept, gone = self.quiz("Cells"), self.quiz("Genes")
        for made in (kept, gone):
            quiz.finish(made["attempt"])
        sent = self.post("/api/quiz-delete", {"ids": [gone["quiz"]["id"]]})
        self.assertEqual([item["id"] for item in sent["value"]["quizzes"]], [kept["quiz"]["id"]])
        self.assertEqual(self.post("/api/quiz-review", {"attempt": gone["attempt"]})["status"], 400)
        self.assertNotIn("Genes", json.dumps(self.post("/api/quiz-progress")["value"]))
        self.assertEqual(self.post("/api/quiz-review", {"attempt": kept["attempt"]})["status"], 200)

    def test_a_bad_list_deletes_nothing(self):
        lesson, made = self.lesson("Cells"), self.quiz("Cells")["quiz"]["id"]
        for ids in (None, [], lesson, [3], [lesson, None], {"0": lesson}):
            with self.subTest(ids=ids):
                self.assertEqual(self.post("/api/lesson-delete", {"ids": ids})["status"], 400)
                self.assertEqual(self.post("/api/quiz-delete", {"ids": ids})["status"], 400)
        self.assertEqual((learn.lessons()[0]["id"], quiz.quizzes()[0]["id"]), (lesson, made))


class About(SettingsCase):
    def test_the_version_is_the_commit_or_says_unknown(self):
        done = study_chat.subprocess.CompletedProcess([], 0, "abc1234 2026-12-25\n", "")
        with patch.object(study_chat.subprocess, "run", return_value=done):
            self.assertEqual(self.post("/api/about")["value"], {"version": "abc1234", "date": "2026-12-25"})
        with patch.object(study_chat.subprocess, "run", side_effect=FileNotFoundError):
            self.assertEqual(self.post("/api/about")["value"], {"version": "", "date": ""})

    def test_only_the_log_and_the_projects_page_can_be_opened(self):
        with patch.object(study_chat.webbrowser, "open") as web, patch.object(study_chat.os, "startfile", create=True) as start:
            self.assertEqual(self.post("/api/about-open", {"what": "github"})["status"], 200)
            self.assertEqual(self.post("/api/about-open", {"what": "log"})["status"], 200)
            for what in (None, "https://example.com", "C:\\x.exe"):
                self.assertEqual(self.post("/api/about-open", {"what": what})["status"], 400)
        web.assert_called_once_with(study_chat.PROJECT_PAGE)
        start.assert_called_once_with(str(study_chat.LOG))


if __name__ == "__main__":
    unittest.main()
