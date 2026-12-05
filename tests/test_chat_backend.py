"""Chat reaches its model only through the backend (Engine phase 1, E3a).

Run from the project folder:  python -m unittest discover -s tests -v
Nothing here talks to LM Studio, starts its server, or loads a model. Requests are caught
before they leave, and the backend sits on a made-up port so a stray request can't reach it.
"""

import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.error import URLError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import study_chat  # noqa: E402
from model_backends import LMStudioBackend  # noqa: E402

PORT = 47999   # not LM Studio's 1234, so these tests show where requests really go
IMAGE = "data:image/png;base64,iVBORw0KGgo="


class CaughtRequest(Exception):
    pass


class ChatRequestsUseTheBackend(unittest.TestCase):
    def setUp(self):
        self.backend = LMStudioBackend("127.0.0.1", PORT)
        self.urls = []

        def refuse(request, timeout=None):
            self.urls.append(request.full_url)
            raise URLError(ConnectionRefusedError("caught by the test"))

        for patch in (mock.patch.object(study_chat, "BACKEND", self.backend),
                      mock.patch.object(study_chat, "urlopen", refuse)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_answers_are_sent_to_the_backends_chat_url(self):
        with self.assertRaises(study_chat.AppError):
            study_chat.stream_completion({"model": "made-up", "stream": True, "messages": []}, 0, 0)
        self.assertEqual(self.urls, [f"http://127.0.0.1:{PORT}/v1/chat/completions"])

    def test_the_image_search_phrase_is_asked_at_the_backends_chat_url(self):
        with self.assertRaises(study_chat.AppError):
            study_chat.image_query("made-up", IMAGE)
        self.assertEqual(self.urls, [f"http://127.0.0.1:{PORT}/v1/chat/completions"])

    def test_model_state_reads_the_backends_server(self):
        study_chat.model_state("made-up")
        self.assertEqual(self.urls, [f"http://127.0.0.1:{PORT}/api/v0/models"])


class StartingTheServerUsesTheBackend(unittest.TestCase):
    def setUp(self):
        # Nothing may leave this test: no request, no lms command, no real waiting.
        def refuse(request, timeout=None):
            raise URLError(ConnectionRefusedError("caught by the test"))
        self.run = mock.Mock()
        for patch in (mock.patch.object(study_chat, "urlopen", refuse),
                      mock.patch.object(study_chat.subprocess, "run", self.run),
                      mock.patch.object(study_chat.time, "sleep", lambda seconds: None)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_a_running_server_is_left_alone(self):
        fake = mock.Mock(available=mock.Mock(return_value=True), start=mock.Mock(return_value=True))
        with mock.patch.object(study_chat, "BACKEND", fake):
            self.assertTrue(study_chat.lm_online())
            study_chat.ensure_lm()
        fake.start.assert_called_once_with()

    def test_a_server_that_wont_start_says_so(self):
        fake = mock.Mock(available=mock.Mock(return_value=False), start=mock.Mock(return_value=False))
        with mock.patch.object(study_chat, "BACKEND", fake):
            self.assertFalse(study_chat.lm_online())
            with self.assertRaises(study_chat.AppError):
                study_chat.ensure_lm()
        fake.start.assert_called_once_with()
        self.run.assert_not_called()   # the backend starts its own server, not this module


if __name__ == "__main__":
    unittest.main()
