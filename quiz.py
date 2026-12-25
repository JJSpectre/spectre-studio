"""The Quiz page (user, 2026-12-25): quizzes written from your notes, their answers and every try at them.

Kept in %LOCALAPPDATA%\\Spectre Studio\\quizzes, outside the project and Git, like the Planner. A question is kept
only if it checks out: four different choices, one of them right, and a quote that really is in the passage it cites.
The key and the explanation stay here until the page may show them, and every score is worked out from saved answers.
"""
import json
import os
import random
import re
import sqlite3
import unicodedata
import uuid
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from pathlib import Path

SIZES = (5, 10, 20)
DIFFICULTIES = ("easy", "medium", "hard")
RANGES = (None, 30, 90)                     # days the Progress page can look back; None is all time
REVEALS = ("each", "end")                   # show the answer after each question, or at the end like a test
MIN_QUOTE = 3                               # words a quote needs, so it points at one place in the passage
LIMITS = {"question": 600, "choice": 300, "why": 1500, "quote": 400}   # characters
# The choices are shuffled, so one that points at the others would point at the wrong ones.
POINTS_AT_CHOICES = re.compile(r"\b(?:all|none|both|neither) of (?:the|these|those)\b|\bboth [a-d] and [a-d]\b", re.I)
PAGES = re.compile(r" \(PDF pages? [^()]*\)$")    # what a source's name adds to its file


class QuizProblem(ValueError):
    """A user-facing quiz storage or validation error."""


# --- What the model writes -------------------------------------------------------------------------------------

def _objects(reply):
    """Every JSON object in a reply, also out of a wrapper, a code fence or a list that was cut off."""
    # A backslash JSON doesn't know, as in \alpha, was meant as a backslash.
    text = re.sub(r'\\(.)', lambda found: found[0] if found[1] in '"\\/bfnrtu' else "\\" + found[0], reply or "",
                  flags=re.S)
    decoder, place = json.JSONDecoder(), 0
    while (place := text.find("{", place)) >= 0:
        try:
            value, place = decoder.raw_decode(text, place)
        except ValueError:
            place += 1
            continue
        nested = value.get("questions")
        yield from (item for item in nested if isinstance(item, dict)) if isinstance(nested, list) else (value,)


def _line(value, limit):
    """Text from the model as one tidy string, or "" if it isn't usable."""
    if not isinstance(value, str) or len(value) > limit:
        return ""
    # JSON reads \frac and \theta as a control character and the rest: put the backslash back.
    for control, letter in (("\f", "f"), ("\b", "b"), ("\t", "t"), ("\r", "r")):
        value = value.replace(control, "\\" + letter)
    return " ".join(value.split())


def _same(text):
    """What two texts have in common when they say the same thing: no case, spacing or end punctuation."""
    return " ".join(text.casefold().split()).strip(" .?!:;")


def _quoted(quote, passage):
    """The passage's own words for this quote, whatever its case, spacing and punctuation. "" if it isn't there."""
    # PDFs join letters into one character, as in "di\ufb00erence": both are read as separate letters.
    quote, passage = (unicodedata.normalize("NFKC", text) for text in (quote, passage))
    words = re.findall(r"\w+", quote)
    if len(words) < MIN_QUOTE:
        return ""
    found = re.search(r"(?<!\w)" + r"[\W_]+".join(map(re.escape, words)) + r"(?!\w)", passage, re.I)
    return " ".join(found[0].split()) if found else ""


def read_questions(reply, passages, avoid=(), shuffle=random):
    """The questions in a model's reply that check out against the passages it was given."""
    found, seen = [], {_same(text) for text in avoid}
    for item in _objects(reply):
        question, why = _line(item.get("question"), LIMITS["question"]), _line(item.get("why"), LIMITS["why"])
        wrong = item.get("wrong")
        if not question or not why or _same(question) in seen or not isinstance(wrong, list) or len(wrong) != 3:
            continue
        choices = [_line(choice, LIMITS["choice"]) for choice in (item.get("correct"), *wrong)]
        if not all(choices) or len({_same(choice) for choice in choices}) != 4 \
                or any(POINTS_AT_CHOICES.search(choice) for choice in choices):
            continue
        number = item.get("source")
        if type(number) is not int or not 1 <= number <= len(passages):
            continue
        metadata, text = passages[number - 1]
        quote = _quoted(_line(item.get("quote"), LIMITS["quote"]), text)
        if not quote:
            continue
        right = choices[0]
        shuffle.shuffle(choices)
        seen.add(_same(question))
        found.append({"question": question, "choices": choices, "answer": choices.index(right), "why": why,
                      "quote": quote, "source": {"name": metadata["source"], **{
                          key: metadata[key] for key in ("page_start", "page_end") if key in metadata}}})
    return found


# --- Saved quizzes and tries -----------------------------------------------------------------------------------

def _file():
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    if not local.is_absolute():
        raise QuizProblem("Windows local app data is unavailable, so quizzes can't be saved.")
    return local / "Spectre Studio" / "quizzes" / "quizzes.sqlite3"


@contextmanager
def _store():
    path = _file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.row_factory = sqlite3.Row
            # info: what was asked for and which model wrote it. wrong: the questions the user called wrong.
            db.execute("CREATE TABLE IF NOT EXISTS quizzes (id TEXT PRIMARY KEY, info TEXT NOT NULL, "
                       "questions TEXT NOT NULL, wrong TEXT NOT NULL, created TEXT NOT NULL)")
            # asked: which of the quiz's questions, in order. answers: the choice for each question answered.
            db.execute("CREATE TABLE IF NOT EXISTS attempts (id TEXT PRIMARY KEY, quiz TEXT NOT NULL, "
                       "asked TEXT NOT NULL, answers TEXT NOT NULL, started TEXT NOT NULL, finished TEXT)")
            yield db
    except (OSError, sqlite3.Error):
        raise QuizProblem("The quiz storage couldn't be accessed.") from None


def _now():
    return datetime.now().isoformat(timespec="microseconds")


def _quiz(row):
    return {"id": row["id"], "info": json.loads(row["info"]), "questions": json.loads(row["questions"]),
            "wrong": set(json.loads(row["wrong"]))}


def _attempt(row):
    return {"id": row["id"], "quiz": row["quiz"], "asked": json.loads(row["asked"]),
            "answers": {int(number): choice for number, choice in json.loads(row["answers"]).items()},
            "finished": row["finished"] is not None}


def _find(db, attempt_id):
    row = db.execute("SELECT * FROM attempts WHERE id = ?", (attempt_id,)).fetchone() \
        if isinstance(attempt_id, str) and _file().is_file() else None
    if row is None:
        raise QuizProblem("That quiz isn't saved on this PC anymore.")
    attempt = _attempt(row)
    return _quiz(db.execute("SELECT * FROM quizzes WHERE id = ?", (attempt["quiz"],)).fetchone()), attempt


def _tries(db, quiz_id):
    return [_attempt(row) for row in db.execute("SELECT * FROM attempts WHERE quiz = ? ORDER BY started, rowid",
                                                (quiz_id,))]


def _score(quiz, attempt):
    """Right answers out of the questions that count: once finished all of them, until then the answered ones."""
    counted = [number for number in attempt["asked"]
               if number not in quiz["wrong"] and (attempt["finished"] or number in attempt["answers"])]
    right = sum(attempt["answers"].get(number) == quiz["questions"][number]["answer"] for number in counted)
    return {"right": right, "counted": len(counted), "percent": round(100 * right / len(counted)) if counted else None}


def _history(quiz, attempts):
    """The best score and number of finished tries, and how far the unfinished one is."""
    finished = [attempt for attempt in attempts if attempt["finished"]]
    unfinished = next((attempt for attempt in attempts if not attempt["finished"]), None)
    percents = [percent for attempt in finished if (percent := _score(quiz, attempt)["percent"]) is not None]
    return {"best": max(percents, default=None), "tries": len(finished),
            "open": {"answered": len(unfinished["answers"]), "total": len(unfinished["asked"])} if unfinished else None}


def _shown(quiz, attempt, number):
    """Whether this question's key may be shown yet."""
    return attempt["finished"] or quiz["info"]["reveal"] == "each" and number in attempt["answers"]


def _view(db, quiz, attempt):
    """One try as the page shows it. The key and explanation go along only for questions already shown."""
    questions = []
    for number in attempt["asked"]:
        saved, chosen = quiz["questions"][number], attempt["answers"].get(number)
        item = {"question": saved["question"], "choices": saved["choices"], "chosen": chosen,
                "flagged": number in quiz["wrong"], "state": "todo" if chosen is None else "answered"}
        if _shown(quiz, attempt, number):
            item["state"] = "right" if chosen == saved["answer"] else "wrong" if chosen is not None else "todo"
            item.update({key: saved[key] for key in ("answer", "why", "quote", "source")})
        questions.append(item)
    score = _score(quiz, attempt) if attempt["finished"] or quiz["info"]["reveal"] == "each" else None
    tries = _tries(db, quiz["id"])
    finished = [item["id"] for item in tries if item["finished"]]
    return {"attempt": attempt["id"], "finished": attempt["finished"], "questions": questions, "score": score,
            "try": finished.index(attempt["id"]) + 1 if attempt["finished"] else None,
            "quiz": {"id": quiz["id"], "note": None, **quiz["info"], **_history(quiz, tries)}}


def _begin(db, quiz):
    asked = [number for number in range(len(quiz["questions"])) if number not in quiz["wrong"]]
    if not asked:
        raise QuizProblem("You marked every question in this quiz as wrong. Make a new quiz.")
    attempt = {"id": uuid.uuid4().hex, "quiz": quiz["id"], "asked": asked, "answers": {}, "finished": False}
    db.execute("INSERT INTO attempts (id, quiz, asked, answers, started) VALUES (?, ?, ?, '{}', ?)",
               (attempt["id"], quiz["id"], json.dumps(asked), _now()))
    return attempt


def create(made):
    """Save a new quiz and start the first try at it."""
    info = {key: value for key, value in made.items() if key != "questions"}
    quiz = {"id": uuid.uuid4().hex, "info": info, "questions": made["questions"], "wrong": set()}
    with _store() as db:
        db.execute("INSERT INTO quizzes (id, info, questions, wrong, created) VALUES (?, ?, ?, '[]', ?)",
                   (quiz["id"], json.dumps(info), json.dumps(quiz["questions"]), _now()))
        return _view(db, quiz, _begin(db, quiz))


def quizzes():
    """Every saved quiz, newest first. Reading never creates the store."""
    if not _file().is_file():
        return []
    with _store() as db:
        listed = []
        for row in db.execute("SELECT * FROM quizzes ORDER BY created DESC, rowid DESC").fetchall():
            quiz = _quiz(row)
            listed.append({"id": quiz["id"], "title": quiz["info"]["title"], "label": quiz["info"]["label"],
                           **_history(quiz, _tries(db, quiz["id"]))})
        return listed


def delete(ids):
    """Delete the chosen quizzes for good, with every try and score. Ones already gone are skipped."""
    if not isinstance(ids, list) or not ids or not all(isinstance(item, str) for item in ids):
        raise QuizProblem("Choose what to delete first.")
    if _file().is_file():
        with _store() as db:
            db.executemany("DELETE FROM attempts WHERE quiz = ?", [(item,) for item in ids])
            db.executemany("DELETE FROM quizzes WHERE id = ?", [(item,) for item in ids])


def start(quiz_id):
    """Continue the unfinished try, or begin another. Questions called wrong aren't asked again."""
    if not isinstance(quiz_id, str) or not _file().is_file():
        raise QuizProblem("That quiz isn't saved on this PC anymore.")
    with _store() as db:
        row = db.execute("SELECT * FROM quizzes WHERE id = ?", (quiz_id,)).fetchone()
        if row is None:
            raise QuizProblem("That quiz isn't saved on this PC anymore.")
        quiz = _quiz(row)
        unfinished = next((attempt for attempt in _tries(db, quiz_id) if not attempt["finished"]), None)
        return _view(db, quiz, unfinished or _begin(db, quiz))


def _asked(attempt, place):
    """The quiz's question at this place in the try."""
    if type(place) is not int or not 0 <= place < len(attempt["asked"]):
        raise QuizProblem("That question isn't in this quiz.")
    return attempt["asked"][place]


def answer(attempt_id, place, choice):
    """Save one answer. A question whose key was shown can't be answered again."""
    with _store() as db:
        quiz, attempt = _find(db, attempt_id)
        number = _asked(attempt, place)
        if type(choice) is not int or not 0 <= choice < 4:
            raise QuizProblem("Choose one of the four answers.")
        if _shown(quiz, attempt, number):
            raise QuizProblem("This question's answer was already shown, so it can't be changed.")
        attempt["answers"][number] = choice
        db.execute("UPDATE attempts SET answers = ? WHERE id = ?", (json.dumps(attempt["answers"]), attempt["id"]))
        return _view(db, quiz, attempt)


def flag(attempt_id, place, wrong):
    """Leave a question out of this quiz's scores and later tries because it's wrong, or put it back."""
    with _store() as db:
        quiz, attempt = _find(db, attempt_id)
        number = _asked(attempt, place)
        if not isinstance(wrong, bool) or not _shown(quiz, attempt, number):
            raise QuizProblem("Answer the question first.")
        quiz["wrong"] = quiz["wrong"] | {number} if wrong else quiz["wrong"] - {number}
        db.execute("UPDATE quizzes SET wrong = ? WHERE id = ?", (json.dumps(sorted(quiz["wrong"])), quiz["id"]))
        return _view(db, quiz, attempt)


def finish(attempt_id):
    """End the try and score it. Questions without an answer count as missed."""
    with _store() as db:
        quiz, attempt = _find(db, attempt_id)
        if not attempt["finished"]:
            db.execute("UPDATE attempts SET finished = ? WHERE id = ?", (_now(), attempt["id"]))
            attempt["finished"] = True
        return _view(db, quiz, attempt)


def missed(attempt_id):
    """What a finished try's quiz was made from, and its questions without a right answer."""
    with _store() as db:
        quiz, attempt = _find(db, attempt_id)
        if not attempt["finished"]:
            raise QuizProblem("Finish this quiz first.")
        questions = [quiz["questions"][number] for number in attempt["asked"] if number not in quiz["wrong"]
                     and attempt["answers"].get(number) != quiz["questions"][number]["answer"]]
        if not questions:
            raise QuizProblem("You didn't miss any questions.")
        return quiz["info"], questions


def cited(attempt_id, place):
    """The saved source of one question whose answer was shown."""
    with _store() as db:
        quiz, attempt = _find(db, attempt_id)
        number = _asked(attempt, place)
        if not _shown(quiz, attempt, number):
            raise QuizProblem("Answer the question first.")
        return quiz["questions"][number]["source"]


def review(attempt_id):
    """A finished try as it ended, also when the quiz was taken again since."""
    with _store() as db:
        quiz, attempt = _find(db, attempt_id)
        if not attempt["finished"]:
            raise QuizProblem("Finish this quiz first.")
        return _view(db, quiz, attempt)


# --- The Progress page ----------------------------------------------------------------------------------------

def _tally(right, counted):
    return {"right": right, "counted": counted, "percent": round(100 * right / counted) if counted else None}


def progress(course="", days=None):
    """Every finished try, oldest first, and how each course and file is going. "" is every course.

    The totals count every try. Courses and files count only the latest answer to each question, so a retake or
    practice replaces the old answer. A question belongs to the course its passage came from.
    """
    if not isinstance(course, str) or isinstance(days, bool) or days not in RANGES:
        raise QuizProblem("Choose the course and time again.")
    tries, latest, wrong, every, partial = [], {}, set(), set(), False
    if _file().is_file():
        since = (datetime.now() - timedelta(days=days)).isoformat() if days else ""
        with _store() as db:
            saved = {row["id"]: _quiz(row) for row in db.execute("SELECT * FROM quizzes")}
            rows = db.execute("SELECT * FROM attempts WHERE finished IS NOT NULL ORDER BY finished, rowid").fetchall()
        for item in saved.values():
            wrong |= {_same(item["questions"][number]["question"]) for number in item["wrong"]}
        for row in rows:
            item, attempt, marks, left = saved[row["quiz"]], _attempt(row), [], 0
            for number in attempt["asked"]:
                if number in item["wrong"]:
                    continue
                asked = item["questions"][number]
                path = PAGES.sub("", asked["source"]["name"])
                every.add(path.split("/")[0])
                if course and path.split("/")[0] != course:
                    left += 1
                    continue
                marks.append((_same(asked["question"]), path, attempt["answers"].get(number) == asked["answer"]))
            if not marks or row["finished"] < since:
                continue
            partial = partial or left > 0
            tries.append({"attempt": attempt["id"], "title": item["info"]["title"], "label": item["info"]["label"],
                          "finished": row["finished"], **_tally(sum(right for _, _, right in marks), len(marks))})
            latest.update({(path, question): right for question, path, right in marks})
    courses, files = {}, {}
    for (path, question), right in latest.items():
        if question not in wrong:
            courses.setdefault(path.split("/")[0], []).append(right)
            files.setdefault(path, []).append(right)
    return {"tries": tries, "partial": partial, "all_courses": sorted(every, key=str.casefold),
            **_tally(sum(item["right"] for item in tries), sum(item["counted"] for item in tries)),
            "courses": [{"name": name, **_tally(sum(marks), len(marks))}
                        for name, marks in sorted(courses.items(), key=lambda item: item[0].casefold())],
            # The notes missed most: the worst share first, then the most missed.
            "files": [{"path": path, "course": path.split("/")[0], "missed": len(marks) - sum(marks), "counted": len(marks)}
                      for path, marks in sorted(files.items(), key=lambda item: (sum(item[1]) / len(item[1]),
                                                                                 sum(item[1]) - len(item[1]), item[0]))
                      if not all(marks)][:5]}
