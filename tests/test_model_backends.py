"""The LM Studio backend behind the Engine page.

Run from the project folder:  python -m unittest discover -s tests -v
LM Studio's HTTP replies are faked and model names are made up (rule 10). Nothing here
talks to LM Studio, starts its server, or loads a model.
"""

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError, URLError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import model_backends  # noqa: E402
from model_backends import BackendError, BackendTimeout, LMStudioBackend  # noqa: E402


def v1_row(key, **fields):
    return {"type": "llm", "key": key, "loaded_instances": [], **fields}


ALPHA = v1_row("maker/alpha-12b", display_name="Alpha 12B", size_bytes=7_000_000_000, params_string="12B",
               quantization={"name": "Q4_K_M"}, max_context_length=131072,
               capabilities={"vision": True, "trained_for_tool_use": True},
               loaded_instances=[{"id": "maker/alpha-12b", "config": {"context_length": 16384}}])
BETA = v1_row("maker/beta-3b", display_name="Beta 3B", size_bytes=2_000_000_000, params_string="3B",
              quantization={"name": "Q8_0"}, max_context_length=32768,
              capabilities={"vision": False, "trained_for_tool_use": False})
# Odd and missing fields. v1 already lists it as loaded, but v0 says it's still loading.
GAMMA = v1_row("maker/gamma-7b", size_bytes="big", capabilities="yes", quantization=None,
               loaded_instances=[{"id": "maker/gamma-7b", "config": {"context_length": 8192}}])
# Two loaded copies, to check that eject unloads both.
DELTA = v1_row("maker/delta-1b", loaded_instances=[{"id": "maker/delta-1b"}, {"id": "maker/delta-1b:2"}])
EMBED = {"type": "embedding", "key": "maker/embed-small", "size_bytes": 80_000_000}
JUNK = ["text", {"type": "llm"}, {"type": "llm", "key": ""}, {"type": "audio", "key": "maker/voice"}]
STATES = {"maker/alpha-12b": "loaded", "maker/beta-3b": "not-loaded", "maker/gamma-7b": "loading",
          "maker/delta-1b": "loaded", "maker/odd": "sleeping"}


class FakeServer:
    """Answers backend._request like LM Studio and records every call."""

    def __init__(self, rows=(ALPHA, BETA, GAMMA, DELTA, EMBED, *JUNK), states=None):
        self.rows, self.states = list(rows), dict(STATES if states is None else states)
        self.calls, self.load_reply, self.v0_broken = [], None, False

    def __call__(self, path, data=None, timeout=6):
        self.calls.append((path, data))
        if path == "/v1/models":
            return {"data": []}
        if path == "/api/v1/models":
            return {"models": self.rows}
        if path == "/api/v0/models":
            if self.v0_broken:
                return {"unexpected": True}
            return {"data": [{"id": key, "state": state} for key, state in self.states.items()]}
        if path == "/api/v1/models/load":
            if isinstance(self.load_reply, Exception):
                raise self.load_reply
            return self.load_reply
        if path == "/api/v1/models/unload":
            return {"instance_id": data["instance_id"]}
        raise AssertionError(f"unexpected call {path}")

    def posts(self):
        return [(path, data) for path, data in self.calls if data is not None]


class BackendCase(unittest.TestCase):
    def setUp(self):
        self.backend = LMStudioBackend()
        self.server = FakeServer()
        self.backend._request = self.server
        self.now = [0.0]
        self.backend.clock = lambda: self.now[0]
        self.backend.sleep = lambda seconds: self.now.__setitem__(0, self.now[0] + seconds)


class Listing(BackendCase):
    def test_every_chat_model_is_listed_with_what_lm_studio_reports(self):
        models, extra = self.backend.list_models()
        by_id = {model["id"]: model for model in models}
        self.assertEqual(list(by_id), ["maker/alpha-12b", "maker/beta-3b", "maker/gamma-7b", "maker/delta-1b"])
        self.assertEqual(extra, {"embedding_models": 1})
        self.assertEqual(by_id["maker/alpha-12b"], {
            "id": "maker/alpha-12b", "name": "Alpha 12B", "vision": True, "tools": True,
            "size": 7_000_000_000, "params": "12B", "quantization": "Q4_K_M", "max_context": 131072,
            "context": 16384, "state": "loaded"})
        # Reported as false: no. Not reported at all (gamma): unknown, never no.
        self.assertEqual((by_id["maker/beta-3b"]["vision"], by_id["maker/beta-3b"]["tools"]), (False, False))

    def test_missing_or_odd_fields_are_not_guessed(self):
        gamma = {model["id"]: model for model in self.backend.list_models()[0]}["maker/gamma-7b"]
        self.assertEqual(gamma["name"], "maker/gamma-7b")
        self.assertEqual((gamma["size"], gamma["params"], gamma["quantization"], gamma["max_context"]),
                         (None, None, None, None))
        self.assertEqual((gamma["vision"], gamma["tools"]), (None, None))

    def test_state_comes_from_v0_not_v1(self):
        gamma = {model["id"]: model for model in self.backend.list_models()[0]}["maker/gamma-7b"]
        self.assertEqual(gamma["state"], "loading")

    def test_unknown_states_are_dropped(self):
        self.assertNotIn("maker/odd", self.backend.states())

    def test_state_is_blank_when_v0_fails(self):
        self.server.v0_broken = True
        with self.assertRaises(BackendError):
            self.backend.states()
        self.assertEqual({model["state"] for model in self.backend.list_models()[0]}, {""})

    def test_unusable_model_list_is_an_error(self):
        self.backend._request = lambda path, data=None, timeout=6: {"models": "none"}
        with self.assertRaises(BackendError):
            self.backend.list_models()

    def test_reading_never_changes_anything(self):
        self.backend.list_models()
        self.backend.states()
        self.backend.instances("maker/alpha-12b")
        self.backend.available()
        self.assertEqual(self.server.posts(), [])

    def test_instances(self):
        self.assertEqual(self.backend.instances("maker/delta-1b"), ["maker/delta-1b", "maker/delta-1b:2"])
        self.assertEqual(self.backend.instances("maker/beta-3b"), [])
        self.assertEqual(self.backend.instances("maker/missing"), [])

    def test_available(self):
        self.assertTrue(self.backend.available())

        def offline(path, data=None, timeout=6):
            raise BackendError("LM Studio didn't answer.")
        self.backend._request = offline
        self.assertFalse(self.backend.available())


class Loading(BackendCase):
    def test_load_returns_the_chat_id(self):
        self.server.load_reply = {"instance_id": "maker/beta-3b"}
        self.assertEqual(self.backend.load("maker/beta-3b"), "maker/beta-3b")
        self.assertEqual(self.server.posts(), [("/api/v1/models/load", {"model": "maker/beta-3b"})])

    def test_slow_load_is_confirmed_through_v0(self):
        self.server.load_reply = BackendTimeout("slow")
        self.server.states["maker/beta-3b"] = "loading"
        original = self.backend.sleep

        def finish_later(seconds):
            original(seconds)
            if self.now[0] >= 6:
                self.server.states["maker/beta-3b"] = "loaded"
        self.backend.sleep = finish_later
        self.assertEqual(self.backend.load("maker/beta-3b"), "maker/beta-3b")
        self.assertGreaterEqual(self.now[0], 6)

    def test_v1_alone_never_confirms_a_load(self):
        # v1 lists gamma as loaded, but v0 keeps saying loading: no confirmation.
        self.server.load_reply = {}
        with self.assertRaises(BackendError) as caught:
            self.backend.load("maker/gamma-7b")
        self.assertIn("hasn't confirmed", str(caught.exception))
        self.assertGreaterEqual(self.now[0], 60)

    def test_load_errors_are_reported(self):
        self.server.load_reply = BackendError("LM Studio couldn't manage the model (HTTP 500).")
        with self.assertRaises(BackendError):
            self.backend.load("maker/beta-3b")

    def test_eject_unloads_every_copy(self):
        self.assertEqual(self.backend.eject("maker/delta-1b"), 2)
        self.assertEqual(self.server.posts(), [("/api/v1/models/unload", {"instance_id": "maker/delta-1b"}),
                                               ("/api/v1/models/unload", {"instance_id": "maker/delta-1b:2"})])

    def test_eject_of_an_unloaded_model_does_nothing(self):
        self.assertEqual(self.backend.eject("maker/beta-3b"), 0)
        self.assertEqual(self.server.posts(), [])


class Http(unittest.TestCase):
    def call(self, failure):
        with mock.patch.object(model_backends, "urlopen", side_effect=failure):
            return LMStudioBackend()._request("/api/v1/models")

    def test_http_error_detail_is_kept(self):
        body = io.BytesIO(json.dumps({"error": {"message": "Model not found"}}).encode())
        error = HTTPError("http://127.0.0.1:1234/api/v1/models", 404, "Not Found", {}, body)
        with self.assertRaises(BackendError) as caught:
            self.call(error)
        self.assertEqual(str(caught.exception), "LM Studio couldn't manage the model (HTTP 404). Model not found")

    def test_timeout_is_its_own_error(self):
        with self.assertRaises(BackendTimeout):
            self.call(URLError(TimeoutError()))

    def test_refused_connection(self):
        with self.assertRaises(BackendError) as caught:
            self.call(URLError(ConnectionRefusedError()))
        self.assertNotIsInstance(caught.exception, BackendTimeout)

    def test_request_goes_only_to_the_local_server(self):
        seen = []

        class Reply(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

        def fake_urlopen(request, timeout):
            seen.append((request.full_url, request.get_method(), timeout))
            return Reply(b'{"ok": true}')
        with mock.patch.object(model_backends, "urlopen", fake_urlopen):
            backend = LMStudioBackend()
            backend._request("/api/v1/models/load", {"model": "maker/beta-3b"}, timeout=300)
        self.assertEqual(seen, [("http://127.0.0.1:1234/api/v1/models/load", "POST", 300)])


class Starting(BackendCase):
    def test_running_server_is_left_alone(self):
        with mock.patch.object(model_backends.subprocess, "run") as run:
            self.assertTrue(self.backend.start())
        run.assert_not_called()

    def test_no_lms_command_means_no_start(self):
        self.backend.available = lambda: False
        with tempfile.TemporaryDirectory() as home, \
                mock.patch.object(model_backends.shutil, "which", return_value=None), \
                mock.patch.object(model_backends.Path, "home", return_value=Path(home)), \
                mock.patch.object(model_backends.subprocess, "run") as run:
            self.assertFalse(self.backend.start())
        run.assert_not_called()

    def test_server_is_started_on_this_pc_only(self):
        answers = iter([False, False, True])
        self.backend.available = lambda: next(answers)
        with mock.patch.object(model_backends.shutil, "which", return_value=r"C:\Tools\lms.exe"), \
                mock.patch.object(model_backends.subprocess, "run") as run:
            self.assertTrue(self.backend.start())
        command = run.call_args.args[0]
        self.assertEqual(command, [r"C:\Tools\lms.exe", "server", "start", "--port", "1234", "--bind", "127.0.0.1"])
        self.assertIs(run.call_args.kwargs["stdin"], model_backends.subprocess.DEVNULL)

    def test_start_help_names_this_backend_and_its_port(self):
        help_text = LMStudioBackend("127.0.0.1", 4321).start_help
        self.assertIn("LM Studio", help_text)
        self.assertIn("4321", help_text)


if __name__ == "__main__":
    unittest.main()
