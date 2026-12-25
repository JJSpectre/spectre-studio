"""No model names, no old model code, and the backend's own name in messages (Engine phase 1, E3h).

Run from the project folder:  python -m unittest discover -s tests -v
Reads the app's source files and calls a few functions with a made-up backend named "Fake Runtime".
Nothing here talks to LM Studio.
"""

import ast
import io
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.error import HTTPError, URLError

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))

import study_chat  # noqa: E402

APP_FILES = ("study_chat.py", "quiz.py", "learn.py", "app_settings.py", "ask_notes.py", "model_backends.py", "study_chat.html")
OLD_NAMES = ("CHAT_MODEL", "STUDY_MODELS", "ACTIVE_MODEL", "PENDING_LOAD", "MANAGED_MODELS",
             "ModelOperationTimeout", "model_api", "model_catalog", "loaded_ids", "display_model",
             "model_options", "pending_load_error", "wait_for_load", "check_load_conflicts",
             "activate_model", "adopt_loaded_model", "activate_selected_model")


def source(name):
    return (PROJECT / name).read_text(encoding="utf-8")


def user_strings(name):
    """Every string constant in a Python file, except docstrings (which may describe LM Studio)."""
    tree = ast.parse(source(name))
    docstrings = {id(node.body[0].value) for node in ast.walk(tree)
                  if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                  and node.body and isinstance(node.body[0], ast.Expr)
                  and isinstance(node.body[0].value, ast.Constant) and isinstance(node.body[0].value.value, str)}
    return [node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings]


class SourceText(unittest.TestCase):
    def test_the_old_model_code_is_gone(self):
        text = source("study_chat.py")
        for name in OLD_NAMES:
            with self.subTest(name=name):
                self.assertIsNone(re.search(rf"\b{name}\b", text), f"{name} is still in study_chat.py")

    def test_no_model_names_in_the_app(self):
        for name in APP_FILES:
            with self.subTest(file=name):
                found = re.search(r"qwen|flint", source(name), re.I)
                self.assertIsNone(found, f"{name} names a model: {found and found.group()}")

    def test_messages_never_say_lm_studio(self):
        for name in ("study_chat.py", "ask_notes.py"):
            with self.subTest(file=name):
                said = [text for text in user_strings(name) if "LM Studio" in text]
                self.assertEqual(said, [], f"{name} has hard-coded LM Studio messages")

    def test_the_page_never_says_lm_studio_outside_comments(self):
        page = re.sub(r"/\*.*?\*/", "", source("study_chat.html"), flags=re.S)
        page = re.sub(r"(?m)^\s*//.*$|(?<=[;{}])\s*//[^\n]*", "", page)
        self.assertNotIn("LM Studio", page)


class BackendNameInMessages(unittest.TestCase):
    def setUp(self):
        self.fake = SimpleNamespace(name="Fake Runtime", base_url="http://127.0.0.1:47999",
                                    chat_url="http://127.0.0.1:47999/v1/chat/completions",
                                    start=lambda: False, available=lambda: False,
                                    start_help="Start Fake Runtime from its own window.")
        patch = mock.patch.object(study_chat, "BACKEND", self.fake)
        patch.start()
        self.addCleanup(patch.stop)

    def failing(self, error):
        def urlopen(request, timeout=None):
            raise error
        return mock.patch.object(study_chat, "urlopen", urlopen)

    def says_backend(self, message):
        self.assertIn("Fake Runtime", message)
        self.assertNotIn("LM Studio", message)

    def test_cant_reach_the_backend(self):
        with self.failing(URLError(ConnectionRefusedError("refused"))), self.assertRaises(study_chat.AppError) as caught:
            study_chat.stream_completion({"model": "made-up", "stream": True, "messages": []}, 0, 0)
        self.says_backend(str(caught.exception))

    def test_the_backend_goes_quiet(self):
        with self.failing(TimeoutError()), self.assertRaises(study_chat.AppError) as caught:
            study_chat.stream_completion({"model": "made-up", "stream": True, "messages": []}, 0, 0)
        self.says_backend(str(caught.exception))

    def test_an_http_error(self):
        error = HTTPError(self.fake.chat_url, 500, "Server Error", {}, io.BytesIO(b'{"error": "out of memory"}'))
        message = str(study_chat.lm_http_error(error))
        self.says_backend(message)
        self.assertIn("out of memory", message)

    def test_reading_an_image_fails(self):
        with self.failing(URLError(ConnectionRefusedError("refused"))), self.assertRaises(study_chat.AppError) as caught:
            study_chat.image_query("made-up", "data:image/png;base64,iVBORw0KGgo=")
        self.says_backend(str(caught.exception))

    def test_the_length_limit_note_and_errors(self):
        replies = {"cut": ("Half an answer", "", [], "length", 5), "empty-cut": ("", "", [], "length", 5),
                   "empty": ("", "", [], "stop", 5)}
        for case, reply in replies.items():
            with self.subTest(case=case), mock.patch.object(study_chat, "stream_completion", lambda *args, r=reply: r):
                if case == "cut":
                    answer = study_chat.generate_answer("made-up", [{"role": "user", "content": "Hi"}])[0]
                    self.says_backend(answer.split("\n\n")[-1])
                else:
                    with self.assertRaises(study_chat.AppError) as caught:
                        study_chat.generate_answer("made-up", [{"role": "user", "content": "Hi"}])
                    self.says_backend(str(caught.exception))

    def test_the_server_wont_start(self):
        with self.assertRaises(study_chat.AppError) as caught:
            study_chat.ensure_lm()
        self.says_backend(str(caught.exception))
        self.assertIn("Start Fake Runtime from its own window.", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
