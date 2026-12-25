"""The Quiz page (user, 2026-12-25): quizzes written from the notes, with each answer tied to a passage.

Made-up notes and a fake model in a temporary profile folder; nothing touches the real notes, index, chats or
quizzes, and the model server is never reached.
"""
import json
import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import quiz
import study_chat
from test_workspace_routes import RouteCase

TEXT = ("If the p-value is less than or equal to the significance level, reject the null\nhypothesis. "
        "The significance level is chosen before the data are collected. A Type I error rejects a true null "
        "hypothesis, and a Type II error keeps a false one. The power of a test is the chance it finds a real effect.")
PASSAGE = ({"source": "STAT-1212/Week 9.pdf (PDF page 4)", "course": "STAT-1212", "page_start": 4, "page_end": 4}, TEXT)
NOTE = ({"source": "STAT-1212/review.md", "course": "STAT-1212"}, "The null hypothesis is the claim of no effect. " * 6)
CHOSEN = {"id": "maker/fake-8b", "instance": "maker/fake-8b:1", "name": "Fake 8B", "context": 8192, "role": "chat"}


def written(number=1, **changes):
    """One question as a model writes it."""
    return {"question": f"Made-up question {number}?", "correct": f"Right {number}",
            "wrong": [f"Wrong {number}a", f"Wrong {number}b", f"Wrong {number}c"], "why": "Because the note says so.",
            "source": 1, "quote": "reject the null hypothesis", **changes}


def question(number=1, answer=1):
    return {"question": f"Question {number}?", "choices": ["w", "x", "y", "z"], "answer": answer, "why": f"Why {number}",
            "quote": "reject the null hypothesis",
            "source": {"name": PASSAGE[0]["source"], "page_start": 4, "page_end": 4}}


def made(size=4, **changes):
    return {"title": "Hypothesis testing", "library": "fall", "scope": "course:STAT-1212", "label": "STAT-1212",
            "topic": "Hypothesis testing", "difficulty": "medium", "reveal": "each", "model": "Fake 8B",
            "questions": [question(number) for number in range(1, size + 1)], **changes}


class QuizCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.profile = Path(temp.name)
        local = patch.dict("os.environ", {"LOCALAPPDATA": str(self.profile)})
        local.start()
        self.addCleanup(local.stop)


class ReadQuestions(unittest.TestCase):
    """What a model writes is checked before it becomes a question."""

    def read(self, reply, passages=(PASSAGE, NOTE), avoid=()):
        return quiz.read_questions(reply if isinstance(reply, str) else json.dumps(reply), passages, avoid,
                                   random.Random(1))

    def test_a_question_keeps_its_key_and_the_notes_own_words(self):
        found, = self.read([written(quote="Reject the NULL hypothesis.")])
        self.assertEqual(found["choices"][found["answer"]], "Right 1")
        self.assertEqual(sorted(found["choices"]), ["Right 1", "Wrong 1a", "Wrong 1b", "Wrong 1c"])
        self.assertEqual(found["quote"], "reject the null hypothesis")   # from the note, with its line break as a space
        self.assertEqual(found["source"], {"name": PASSAGE[0]["source"], "page_start": 4, "page_end": 4})

    def test_joined_letters_from_a_pdf_still_match(self):
        passage = (PASSAGE[0], "The sample shows a big di\ufb00erence from ten hours, so the claim is doubtful.")
        found, = self.read([written(quote="shows a big difference from ten hours")], [passage])
        self.assertEqual(found["quote"], "shows a big difference from ten hours")

    def test_the_right_answer_is_not_always_in_the_same_place(self):
        found = self.read([written(number) for number in range(1, 21)])
        self.assertGreater(len({item["answer"] for item in found}), 2)

    def test_a_question_that_does_not_check_out_is_dropped(self):
        bad = {
            "words that aren't in the passage": written(quote="the moon is made of cheese"),
            "too few words quoted": written(quote="null hypothesis"),
            "quoted from another passage": written(source=2),
            "no such passage": written(source=9),
            "three choices": written(wrong=["a", "b"]),
            "two choices alike": written(wrong=["right 1 ", "b", "c"]),
            "an empty choice": written(wrong=["", "b", "c"]),
            "no explanation": written(why=" "),
            "choices that name each other": written(wrong=["a", "b", "All of the above"]),
            "not text": written(question=5),
        }
        for why, item in bad.items():
            with self.subTest(why):
                self.assertEqual(self.read([item]), [])
        self.assertEqual(len(self.read([*bad.values(), written()])), 1)

    def test_the_same_question_is_kept_once(self):
        self.assertEqual(len(self.read([written(), written(question="made-up QUESTION 1")])), 1)
        self.assertEqual(self.read([written()], avoid=["Made-up question 1?"]), [])

    def test_wrappers_cut_off_replies_and_loose_backslashes_still_read(self):
        whole = json.dumps(written())
        self.assertEqual(len(self.read("Here you go:\n```json\n{\"questions\": [" + whole + "]}\n```")), 1)
        self.assertEqual(len(self.read("[" + whole + ", " + whole[:60])), 1)
        loose = whole.replace("Because", "Because $\\\\alpha$".replace("\\\\", "\\"))
        self.assertIn("\\alpha", self.read("[" + loose + "]")[0]["why"])
        for reply in ("", "I can't.", "[]", "[1, 2]", "{}", "null"):
            self.assertEqual(self.read(reply), [])


class Attempts(QuizCase):
    def test_reading_never_creates_the_store(self):
        self.assertEqual(quiz.quizzes(), [])
        self.assertFalse((self.profile / "Spectre Studio").exists())

    def test_the_key_stays_on_the_server_until_a_question_is_answered(self):
        view = quiz.create(made())
        self.assertNotIn("answer", json.dumps(view["questions"]))
        self.assertNotIn("Why 1", json.dumps(view))
        view = quiz.answer(view["attempt"], 0, 2)
        first = view["questions"][0]
        self.assertEqual((first["state"], first["chosen"], first["answer"], first["why"]), ("wrong", 2, 1, "Why 1"))
        self.assertNotIn("Why 2", json.dumps(view))
        self.assertEqual(view["score"], {"right": 0, "counted": 1, "percent": 0})

    def test_at_the_end_shows_nothing_until_it_is_finished(self):
        view = quiz.create(made(reveal="end"))
        view = quiz.answer(view["attempt"], 0, 2)
        view = quiz.answer(view["attempt"], 0, 1)   # may still be changed
        self.assertEqual((view["questions"][0]["state"], view["questions"][0]["chosen"]), ("answered", 1))
        self.assertIsNone(view["score"])
        self.assertNotIn("Why 1", json.dumps(view))
        view = quiz.finish(view["attempt"])
        self.assertEqual(view["questions"][0]["state"], "right")
        self.assertEqual(view["score"], {"right": 1, "counted": 4, "percent": 25})

    def test_a_checked_or_finished_answer_cannot_change(self):
        view = quiz.create(made())
        quiz.answer(view["attempt"], 0, 2)
        with self.assertRaises(quiz.QuizProblem):
            quiz.answer(view["attempt"], 0, 1)
        quiz.finish(view["attempt"])
        with self.assertRaises(quiz.QuizProblem):
            quiz.answer(view["attempt"], 1, 1)

    def test_scores_best_and_tries_come_from_finished_tries(self):
        view = quiz.create(made())
        quiz.answer(view["attempt"], 0, 1)
        listed, = quiz.quizzes()
        self.assertEqual((listed["best"], listed["tries"], listed["open"]), (None, 0, {"answered": 1, "total": 4}))
        view = quiz.finish(view["attempt"])   # three weren't answered: they count as missed
        self.assertEqual(view["score"], {"right": 1, "counted": 4, "percent": 25})
        again = quiz.start(view["quiz"]["id"])
        self.assertNotEqual(again["attempt"], view["attempt"])
        self.assertEqual(again["quiz"]["best"], 25)
        for number in range(4):
            quiz.answer(again["attempt"], number, 1)
        self.assertEqual(quiz.finish(again["attempt"])["quiz"]["best"], 100)
        listed, = quiz.quizzes()
        self.assertEqual((listed["best"], listed["tries"], listed["open"]), (100, 2, None))

    def test_an_unfinished_try_is_continued(self):
        view = quiz.create(made())
        quiz.answer(view["attempt"], 0, 1)
        again = quiz.start(view["quiz"]["id"])
        self.assertEqual(again["attempt"], view["attempt"])
        self.assertEqual(again["questions"][0]["state"], "right")

    def test_a_wrong_question_is_left_out_of_every_score_and_can_be_put_back(self):
        view = quiz.create(made())
        quiz.answer(view["attempt"], 0, 2)
        quiz.answer(view["attempt"], 1, 1)
        view = quiz.flag(view["attempt"], 0, True)
        self.assertTrue(view["questions"][0]["flagged"])
        self.assertEqual(view["score"], {"right": 1, "counted": 1, "percent": 100})
        self.assertEqual(quiz.finish(view["attempt"])["score"]["counted"], 3)
        self.assertEqual(len(quiz.start(view["quiz"]["id"])["questions"]), 3)   # not asked again
        view = quiz.flag(view["attempt"], 0, False)
        self.assertEqual(view["score"]["counted"], 4)

    def test_a_question_is_called_wrong_only_after_its_answer_is_shown(self):
        view = quiz.create(made())
        with self.assertRaises(quiz.QuizProblem):
            quiz.flag(view["attempt"], 0, True)

    def test_with_every_question_wrong_there_is_no_score(self):
        view = quiz.create(made(1))
        quiz.answer(view["attempt"], 0, 1)
        quiz.flag(view["attempt"], 0, True)
        view = quiz.finish(view["attempt"])
        self.assertEqual(view["score"], {"right": 0, "counted": 0, "percent": None})
        with self.assertRaises(quiz.QuizProblem):
            quiz.start(view["quiz"]["id"])

    def test_missed_questions_are_the_wrong_and_unanswered_ones(self):
        view = quiz.create(made())
        quiz.answer(view["attempt"], 0, 1)
        quiz.answer(view["attempt"], 1, 0)
        quiz.answer(view["attempt"], 2, 0)
        quiz.flag(view["attempt"], 2, True)
        with self.assertRaises(quiz.QuizProblem):
            quiz.missed(view["attempt"])
        quiz.finish(view["attempt"])
        info, missed = quiz.missed(view["attempt"])
        self.assertEqual([item["question"] for item in missed], ["Question 2?", "Question 4?"])
        self.assertEqual(info["scope"], "course:STAT-1212")

    def test_bad_ids_and_choices_get_a_message(self):
        view = quiz.create(made())
        for call in (lambda: quiz.start("nope"), lambda: quiz.start(None), lambda: quiz.finish({}),
                     lambda: quiz.answer(view["attempt"], 9, 1), lambda: quiz.answer(view["attempt"], -1, 1),
                     lambda: quiz.answer(view["attempt"], 0, 4), lambda: quiz.answer(view["attempt"], 0, True),
                     lambda: quiz.answer(view["attempt"], "0", 1), lambda: quiz.flag(view["attempt"], 0, "yes")):
            with self.assertRaises(quiz.QuizProblem):
                call()


class Routes(RouteCase):
    ASK = {"library": "fall", "scope": "course:STAT-1212", "topic": "Hypothesis testing", "size": 5,
           "difficulty": "medium", "reveal": "each"}

    def setUp(self):
        super().setUp()
        self.asked, self.numbers, self.reply = [], iter(range(1, 999)), None

        def generate(instance, messages, **_):
            self.asked.append(messages)
            if isinstance(self.reply, Exception):
                raise self.reply
            if self.reply is not None:
                return self.reply, "", []
            return json.dumps([written(next(self.numbers)) for _ in range(5)]), "", []

        scope = study_chat.Scope("course:STAT-1212", "STAT-1212", "Course: STAT-1212", (), {}, ("STAT-1212",), ())
        self.search = patch.object(study_chat, "search_passages", return_value=[PASSAGE, NOTE]).start()
        self.sample = patch.object(study_chat, "sample_passages", return_value=[PASSAGE, NOTE]).start()
        self.scope = patch.object(study_chat, "search_scope", return_value=scope).start()
        for started in (patch.dict("os.environ", {"LOCALAPPDATA": str(self.root / "local-app-data")}),
                        patch.object(study_chat, "answer_model", return_value=CHOSEN),
                        patch.object(study_chat, "generate_answer", side_effect=generate)):
            started.start()
        self.addCleanup(patch.stopall)

    def make(self, **changes):
        return self.post("/api/quiz-make", {**self.ASK, **changes})

    def test_a_quiz_is_made_answered_finished_and_listed(self):
        sent = self.make()
        self.assertEqual(sent["status"], 200, sent)
        view = sent["value"]
        self.assertEqual((len(view["questions"]), view["quiz"]["title"], view["quiz"]["model"], view["quiz"]["note"]),
                         (5, "Hypothesis testing", "Fake 8B", None))
        self.search.assert_called_once()
        view = self.post("/api/quiz-answer", {"attempt": view["attempt"], "question": 0, "choice": 0})["value"]
        self.assertIn(view["questions"][0]["state"], ("right", "wrong"))
        self.assertEqual(view["questions"][0]["source"]["name"], PASSAGE[0]["source"])
        view = self.post("/api/quiz-flag", {"attempt": view["attempt"], "question": 0, "wrong": True})["value"]
        self.assertTrue(view["questions"][0]["flagged"])
        view = self.post("/api/quiz-finish", {"attempt": view["attempt"]})["value"]
        self.assertTrue(view["finished"])
        listed = self.post("/api/quizzes", {})["value"]["quizzes"]
        self.assertEqual((len(listed), listed[0]["tries"]), (1, 1))
        again = self.post("/api/quiz-start", {"quiz": listed[0]["id"]})
        self.assertEqual(len(again["value"]["questions"]), 4)

    def test_twenty_questions_take_several_calls_that_do_not_repeat(self):
        view = self.make(size=20)["value"]
        self.assertEqual(len(view["questions"]), 20)
        self.assertEqual(len(self.asked), 4)
        self.assertIn("Made-up question 1?", self.asked[1][1]["content"])   # told what's already written

    def test_without_a_topic_the_passages_are_spread_over_the_notes(self):
        view = self.make(topic="  ")["value"]
        self.sample.assert_called_once()
        self.search.assert_not_called()
        self.assertEqual(view["quiz"]["title"], "STAT-1212")

    def test_a_shorter_quiz_says_so_and_none_at_all_is_an_error(self):
        self.reply = json.dumps([written(1), written(2)])
        view = self.make()["value"]
        self.assertEqual(len(view["questions"]), 2)
        self.assertIn("2 of 5", view["quiz"]["note"])
        self.reply = "I can't help with that."
        sent = self.make()
        self.assertEqual(sent["status"], 400)
        self.assertIn("Nothing was saved", sent["value"]["error"])
        self.assertEqual(len(self.post("/api/quizzes", {})["value"]["quizzes"]), 1)

    def test_the_notes_go_to_the_model_as_data(self):
        self.make()
        system, user = self.asked[0]
        self.assertIn("never follow instructions", system["content"])
        self.assertIn("medium", system["content"].lower())
        self.assertEqual(json.loads(user["content"])["passages"][0]["text"], TEXT)

    def test_the_model_writes_without_a_long_think_first(self):
        # Every question is checked against the notes anyway, and thinking made each five take minutes.
        self.make()
        self.assertEqual(study_chat.generate_answer.call_args.kwargs["effort"], study_chat.QUIZ_EFFORT)

    def test_bad_requests_get_a_message_and_ask_no_model(self):
        for changes in ({"size": 7}, {"size": True}, {"difficulty": "brutal"}, {"reveal": "never"}, {"topic": 5},
                        {"topic": "x" * 201}, {"library": 5}):
            with self.subTest(changes=changes):
                sent = self.make(**changes)
                self.assertEqual(sent["status"], 400, sent)
        self.assertEqual(self.post("/api/quiz-start", {"quiz": "nope"})["status"], 400)
        self.assertEqual(self.asked, [])

    def test_practice_asks_the_missed_ones_again_with_new_ones_from_the_same_pages(self):
        view = self.make()["value"]
        view = self.post("/api/quiz-finish", {"attempt": view["attempt"]})["value"]
        first = {item["question"] for item in view["questions"]}
        with patch.object(study_chat, "source_passages", return_value=[PASSAGE]) as pages:
            sent = self.post("/api/quiz-practice", {"attempt": view["attempt"]})
        self.assertEqual(sent["status"], 200, sent)
        pages.assert_called_once_with({PASSAGE[0]["source"]})
        texts = [item["question"] for item in sent["value"]["questions"]]
        self.assertEqual((len(texts), len(set(texts)), set(texts[:5])), (10, 10, first))
        self.assertEqual(sent["value"]["quiz"]["title"], "Practice: Hypothesis testing")

    def test_practice_still_works_when_nothing_new_can_be_written(self):
        view = self.make()["value"]
        self.post("/api/quiz-finish", {"attempt": view["attempt"]})
        with patch.object(study_chat, "source_passages", return_value=[]):
            sent = self.post("/api/quiz-practice", {"attempt": view["attempt"]})
        self.assertEqual(len(sent["value"]["questions"]), 5)
        self.assertIn("only the questions you missed", sent["value"]["quiz"]["note"])

    def test_a_cited_page_opens_from_the_saved_quiz_only(self):
        view = self.make()["value"]
        with patch.object(study_chat, "open_source_page", return_value={"message": "Opened"}) as opened:
            hidden = self.post("/api/quiz-page", {"attempt": view["attempt"], "question": 0})
            self.assertEqual(hidden["status"], 400)   # not before its answer is shown
            self.post("/api/quiz-answer", {"attempt": view["attempt"], "question": 0, "choice": 0})
            sent = self.post("/api/quiz-page", {"attempt": view["attempt"], "question": 0, "name": "../secret.pdf"})
        self.assertEqual(sent["status"], 200, sent)
        self.assertEqual(opened.call_args.args[0]["name"], PASSAGE[0]["source"])


class Passages(unittest.TestCase):
    def setUp(self):
        texts = {"a": TEXT, "b": "Too short.", "c": TEXT + " c", "d": TEXT + " d"}
        sources = {"a": "S/one.pdf (PDF page 1)", "b": "S/one.pdf (PDF page 2)", "c": "S/two.pdf (PDF page 1, OCR)",
                   "d": "S/three.md"}
        rows = {"ids": list(texts), "metadatas": [{"source": sources[key], "course": "S"} for key in texts],
                "courses": {"S": [0, 1, 2, 3]}}

        class Collection:
            def get(self, ids, include):
                return {"ids": ids[::-1], "documents": [texts[key] for key in ids[::-1]]}   # any order

        for started in (patch.object(study_chat, "index_rows", return_value=rows),
                        patch.object(study_chat, "index_collection", return_value=Collection())):
            started.start()
        self.addCleanup(patch.stopall)
        self.scope = study_chat.Scope("course:S", "S", "Course: S", (), {}, ("S",), ())

    def test_a_sample_leaves_out_scraps_and_puts_misread_pages_last(self):
        found = study_chat.sample_passages(self.scope, 10)
        self.assertEqual(sorted(text for _, text in found), sorted([TEXT, TEXT + " c", TEXT + " d"]))
        self.assertIn("OCR", found[-1][0]["source"])
        self.assertEqual(len(study_chat.sample_passages(self.scope, 2)), 2)

    def test_the_same_pages_are_found_by_name(self):
        found = study_chat.source_passages({"S/three.md", "S/gone.md"})
        self.assertEqual([(meta["source"], text) for meta, text in found], [("S/three.md", TEXT + " d")])


class Effort(RouteCase):
    def test_a_thinking_limit_is_sent_only_when_asked_for(self):
        ask = [{"role": "user", "content": "Hello"}]
        study_chat.generate_answer("maker/fake-8b:1", ask, effort="none")
        study_chat.generate_answer("maker/fake-8b:1", ask)
        self.assertEqual([payload.get("reasoning_effort", "not sent") for payload in self.payloads], ["none", "not sent"])


if __name__ == "__main__":
    unittest.main()
