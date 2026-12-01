"""Engine page: saved choices, model catalog, roles and ask-first loading.

Run from the project folder:  python -m unittest discover -s tests -v
LM Studio is faked and model names are made up (rule 10). The settings file is a
temporary file. Nothing here reads the real notes, index, saved chats or engine.json,
or talks to LM Studio.
"""

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))

import study_chat  # noqa: E402


class EngineSettingsFile(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="spectre-engine-test-")
        self.file = Path(self._temp.name) / "engine.json"
        patch = mock.patch.object(study_chat, "ENGINE_FILE", self.file)
        patch.start()
        self.addCleanup(patch.stop)

    def tearDown(self):
        self._temp.cleanup()

    def test_missing_file_means_nothing_chosen(self):
        settings = study_chat.load_engine_settings()
        self.assertEqual(settings, {"roles": {"chat": None, "image": None, "code": None},
                                    "keep_loaded": [], "damaged": False})

    def test_saved_choices_come_back(self):
        study_chat.save_engine_settings({"roles": {"chat": "maker/alpha-12b", "image": "maker/alpha-12b",
                                                   "code": None},
                                         "keep_loaded": ["maker/beta-3b", "maker/beta-3b"]})
        settings = study_chat.load_engine_settings()
        self.assertEqual(settings["roles"], {"chat": "maker/alpha-12b", "image": "maker/alpha-12b", "code": None})
        self.assertEqual(settings["keep_loaded"], ["maker/beta-3b"])
        self.assertFalse(settings["damaged"])
        self.assertEqual(list(self.file.parent.glob(".*saving")), [])   # no temporary file left behind

    def test_damaged_file_is_reported_not_trusted(self):
        for content in ("{not json", "[1, 2]", '"text"'):
            with self.subTest(content=content):
                self.file.write_text(content, encoding="utf-8")
                settings = study_chat.load_engine_settings()
                self.assertTrue(settings["damaged"])
                self.assertEqual(settings["roles"], {"chat": None, "image": None, "code": None})

    def test_invalid_entries_are_ignored(self):
        self.file.write_text(json.dumps({
            "roles": {"chat": 7, "image": "", "code": "maker/alpha-12b", "other": "maker/x"},
            "keep_loaded": ["maker/beta-3b", 5, "", None]}), encoding="utf-8")
        settings = study_chat.load_engine_settings()
        self.assertEqual(settings["roles"], {"chat": None, "image": None, "code": "maker/alpha-12b"})
        self.assertEqual(settings["keep_loaded"], ["maker/beta-3b"])
        self.assertFalse(settings["damaged"])

    def test_settings_file_is_kept_out_of_git(self):
        lines = (PROJECT / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertIn("/engine.json", lines)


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
EMBED = {"type": "embedding", "key": "maker/embed-small", "size_bytes": 80_000_000}
JUNK = ["text", {"type": "llm"}, {"type": "llm", "key": ""}, {"type": "audio", "key": "maker/voice"}]


class FakeLMStudio:
    """Answers model_api and lm_json the way LM Studio would, and records every call."""

    def __init__(self, rows, states, online=True, v0_works=True):
        self.rows, self.states, self.online, self.v0_works = rows, states, online, v0_works
        self.calls = []

    def model_api(self, path, data=None, timeout=6):
        self.calls.append(("model_api", path, data))
        if not self.online:
            raise study_chat.AppError("LM Studio didn't complete the model operation.")
        if path == "/api/v1/models":
            return {"models": self.rows}
        raise AssertionError(f"unexpected LM Studio call {path}")

    def lm_json(self, path, data=None, timeout=5):
        self.calls.append(("lm_json", path, data))
        if not self.online or not self.v0_works:
            raise OSError("connection refused")
        if path == "/api/v0/models":
            return {"data": [{"id": key, "state": state} for key, state in self.states.items()]}
        raise AssertionError(f"unexpected LM Studio call {path}")


class EngineCase(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="spectre-engine-test-")
        self.file = Path(self._temp.name) / "engine.json"
        patch = mock.patch.object(study_chat, "ENGINE_FILE", self.file)
        patch.start()
        self.addCleanup(patch.stop)

    def tearDown(self):
        self._temp.cleanup()

    def lm(self, rows=(ALPHA, BETA, GAMMA, EMBED, *JUNK), states=None, **options):
        fake = FakeLMStudio(list(rows), states if states is not None else
                            {"maker/alpha-12b": "loaded", "maker/beta-3b": "not-loaded", "maker/gamma-7b": "loading"},
                            **options)
        for name in ("model_api", "lm_json"):
            patch = mock.patch.object(study_chat, name, getattr(fake, name))
            patch.start()
            self.addCleanup(patch.stop)
        return fake

    def save(self, roles=None, keep=()):
        study_chat.save_engine_settings({"roles": {"chat": None, "image": None, "code": None, **(roles or {})},
                                         "keep_loaded": list(keep)})


class EngineCatalog(EngineCase):
    def test_every_chat_model_is_listed_with_what_lm_studio_reports(self):
        self.lm()
        models, embedding = study_chat.engine_models()
        by_id = {model["id"]: model for model in models}
        self.assertEqual(list(by_id), ["maker/alpha-12b", "maker/beta-3b", "maker/gamma-7b"])
        self.assertEqual(embedding, 1)
        self.assertEqual(by_id["maker/alpha-12b"], {
            "id": "maker/alpha-12b", "name": "Alpha 12B", "vision": True, "tools": True,
            "size": 7_000_000_000, "params": "12B", "quantization": "Q4_K_M", "max_context": 131072,
            "context": 16384, "state": "loaded", "keep_loaded": False})
        self.assertFalse(by_id["maker/beta-3b"]["vision"] or by_id["maker/beta-3b"]["tools"])

    def test_missing_or_odd_fields_are_not_guessed(self):
        self.lm()
        gamma = {model["id"]: model for model in study_chat.engine_models()[0]}["maker/gamma-7b"]
        self.assertEqual(gamma["name"], "maker/gamma-7b")
        self.assertEqual((gamma["size"], gamma["params"], gamma["quantization"], gamma["max_context"]),
                         (None, None, None, None))
        self.assertFalse(gamma["vision"] or gamma["tools"])

    def test_loaded_state_comes_from_v0_not_v1(self):
        self.lm()
        gamma = {model["id"]: model for model in study_chat.engine_models()[0]}["maker/gamma-7b"]
        self.assertEqual(gamma["state"], "loading")

    def test_state_is_unknown_when_v0_fails(self):
        self.lm(v0_works=False)
        self.assertEqual({model["state"] for model in study_chat.engine_models()[0]}, {""})

    def test_keep_loaded_is_marked(self):
        self.save(keep=["maker/beta-3b"])
        self.lm()
        self.assertEqual([model["id"] for model in study_chat.engine_models()[0] if model["keep_loaded"]],
                         ["maker/beta-3b"])

    def test_catalog_only_reads(self):
        fake = self.lm()
        study_chat.engine_status()
        self.assertEqual({(kind, path) for kind, path, _ in fake.calls},
                         {("model_api", "/api/v1/models"), ("lm_json", "/api/v0/models")})
        self.assertTrue(all(data is None for _, _, data in fake.calls))
        self.assertFalse(self.file.exists())   # reading never creates or rewrites the settings file


class EngineRoles(EngineCase):
    def roles(self):
        return study_chat.engine_status()["roles"]

    def test_saved_choices_are_used(self):
        self.save({"chat": "maker/beta-3b", "image": "maker/alpha-12b", "code": "maker/beta-3b"})
        self.lm()
        self.assertEqual({role: (value["model"], value["source"]) for role, value in self.roles().items()},
                         {"chat": ("maker/beta-3b", "saved"), "image": ("maker/alpha-12b", "saved"),
                          "code": ("maker/beta-3b", "saved")})

    def test_nothing_saved_uses_the_one_loaded_model(self):
        self.lm()
        self.assertEqual({role: (value["model"], value["source"]) for role, value in self.roles().items()},
                         {role: ("maker/alpha-12b", "loaded") for role in ("chat", "image", "code")})

    def test_several_or_no_loaded_models_ask_to_choose(self):
        for states in ({"maker/alpha-12b": "loaded", "maker/beta-3b": "loaded"},
                       {"maker/alpha-12b": "not-loaded", "maker/beta-3b": "not-loaded"}):
            with self.subTest(states=states):
                self.lm(states=states)
                self.assertEqual({value["source"] for value in self.roles().values()}, {"choose"})

    def test_keep_loaded_models_are_not_counted(self):
        self.save(keep=["maker/beta-3b"])
        self.lm(states={"maker/alpha-12b": "loaded", "maker/beta-3b": "loaded"})
        self.assertEqual(self.roles()["chat"], {"model": "maker/alpha-12b", "source": "loaded", "note": None})

    def test_image_role_needs_vision(self):
        self.save({"image": "maker/beta-3b"})
        self.lm(states={"maker/beta-3b": "loaded"})
        self.assertEqual(self.roles()["image"], {"model": None, "source": "choose", "note": "no-vision"})
        self.assertEqual(self.roles()["chat"]["model"], "maker/beta-3b")   # chat has no such need

    def test_uninstalled_choice_is_noted(self):
        self.save({"chat": "maker/removed-9b"})
        self.lm()
        self.assertEqual(self.roles()["chat"], {"model": "maker/alpha-12b", "source": "loaded", "note": "not-installed"})

    def test_offline_keeps_saved_choices_unchecked(self):
        self.save({"chat": "maker/alpha-12b"})
        self.lm(online=False)
        status = study_chat.engine_status()
        self.assertFalse(status["online"])
        self.assertEqual(status["models"], [])
        self.assertEqual(status["roles"]["chat"], {"model": "maker/alpha-12b", "source": "saved", "note": None})
        self.assertEqual(status["roles"]["code"]["source"], "choose")

    def test_embedder_is_reported_from_its_settings(self):
        self.lm()
        self.assertEqual(study_chat.engine_status()["embedder"],
                         {"model": study_chat.EMBED_MODEL, "device": study_chat.EMBED_DEVICE})


class EngineRoute(EngineCase):
    def post(self, path, body=b"{}", token=None):
        handler = study_chat.Handler.__new__(study_chat.Handler)
        handler.path = path
        handler.headers = {"Host": f"{study_chat.HOST}:{study_chat.PORT}", "Origin": study_chat.ORIGIN,
                           "X-Study-Token": study_chat.TOKEN if token is None else token,
                           "Content-Length": str(len(body))}
        handler.rfile = io.BytesIO(body)
        sent = {}
        handler.reply = lambda status, value, as_html=False: sent.update(status=status, value=value)
        handler.do_POST()
        return sent

    def test_route_answers_while_other_work_runs(self):
        self.lm()
        self.assertTrue(study_chat.WORK.acquire(blocking=False))
        try:
            sent = self.post("/api/engine")
        finally:
            study_chat.WORK.release()
        self.assertEqual(sent["status"], 200)
        self.assertEqual(len(sent["value"]["models"]), 3)

    def test_route_needs_the_page_token(self):
        fake = self.lm()
        sent = self.post("/api/engine", token="not-the-page-token")
        self.assertEqual(sent["status"], 403)
        self.assertEqual(fake.calls, [])   # refused before asking LM Studio anything


class EngineChoices(EngineRoute):
    def saved(self):
        return json.loads(self.file.read_text(encoding="utf-8"))

    def choose(self, path, **body):
        return self.post(path, json.dumps(body).encode("utf-8"))

    def test_role_is_saved_and_nothing_is_loaded(self):
        fake = self.lm()
        sent = self.choose("/api/engine-role", role="code", model="maker/beta-3b")
        self.assertEqual(sent["status"], 200)
        self.assertEqual(self.saved()["roles"]["code"], "maker/beta-3b")
        self.assertEqual(sent["value"]["roles"]["code"], {"model": "maker/beta-3b", "source": "saved", "note": None})
        # Only reads went to LM Studio: no load or unload request was made.
        self.assertTrue(all(data is None and path in ("/api/v1/models", "/api/v0/models")
                            for _, path, data in fake.calls))

    def test_other_roles_are_kept(self):
        self.save({"chat": "maker/alpha-12b", "image": "maker/alpha-12b"}, keep=["maker/beta-3b"])
        self.lm()
        self.choose("/api/engine-role", role="code", model="maker/gamma-7b")
        self.assertEqual(self.saved(), {"roles": {"chat": "maker/alpha-12b", "image": "maker/alpha-12b",
                                                  "code": "maker/gamma-7b"}, "keep_loaded": ["maker/beta-3b"]})

    def test_bad_choices_are_refused_and_nothing_is_saved(self):
        self.lm()
        cases = [({"role": "image", "model": "maker/beta-3b"}, "doesn't report vision"),
                 ({"role": "chat", "model": "maker/removed-9b"}, "isn't installed"),
                 ({"role": "chat", "model": "maker/embed-small"}, "isn't installed"),
                 ({"role": "admin", "model": "maker/alpha-12b"}, "Choose Chat"),
                 ({"role": "chat", "model": ""}, "Choose an installed model"),
                 ({"role": "chat", "model": 5}, "Choose an installed model")]
        for body, message in cases:
            with self.subTest(body=body):
                sent = self.choose("/api/engine-role", **body)
                self.assertEqual(sent["status"], 400)
                self.assertIn(message, sent["value"]["error"])
        self.assertFalse(self.file.exists())

    def test_keep_loaded_turns_on_and_off(self):
        self.lm()
        sent = self.choose("/api/engine-keep", model="maker/beta-3b", keep=True)
        self.assertEqual(sent["status"], 200)
        self.assertEqual(self.saved()["keep_loaded"], ["maker/beta-3b"])
        self.assertTrue({m["id"]: m for m in sent["value"]["models"]}["maker/beta-3b"]["keep_loaded"])
        self.choose("/api/engine-keep", model="maker/beta-3b", keep=True)   # twice is still once
        self.assertEqual(self.saved()["keep_loaded"], ["maker/beta-3b"])
        self.choose("/api/engine-keep", model="maker/beta-3b", keep=False)
        self.assertEqual(self.saved()["keep_loaded"], [])

    def test_keep_loaded_refuses_bad_input(self):
        self.lm()
        for body in ({"model": "maker/removed-9b", "keep": True}, {"model": "maker/beta-3b", "keep": "yes"},
                     {"model": None, "keep": True}):
            with self.subTest(body=body):
                self.assertEqual(self.choose("/api/engine-keep", **body)["status"], 400)
        self.assertFalse(self.file.exists())

    def test_choices_need_lm_studio(self):
        self.lm(online=False)
        sent = self.choose("/api/engine-role", role="chat", model="maker/alpha-12b")
        self.assertEqual(sent["status"], 400)
        self.assertFalse(self.file.exists())

    def test_save_failure_is_reported(self):
        self.lm()
        with mock.patch("index_report.write_report", side_effect=PermissionError("locked")):
            sent = self.choose("/api/engine-role", role="chat", model="maker/alpha-12b")
        self.assertEqual(sent["status"], 500)
        self.assertIn("couldn't save", sent["value"]["error"])

    def test_choices_answer_while_other_work_runs(self):
        self.lm()
        self.assertTrue(study_chat.WORK.acquire(blocking=False))
        try:
            sent = self.choose("/api/engine-role", role="chat", model="maker/alpha-12b")
        finally:
            study_chat.WORK.release()
        self.assertEqual(sent["status"], 200)


if __name__ == "__main__":
    unittest.main()
