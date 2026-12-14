"""Engine page: saved choices, model catalog, roles and ask-first loading.

Run from the project folder:  python -m unittest discover -s tests -v
The model backend is faked at its interface (list models, states, load, eject), so these
tests don't depend on LM Studio; its own parsing is tested in test_model_backends.py.
Model names are made up (rule 10). The settings file is a temporary file. Nothing here
reads the real notes, index, saved chats or engine.json, or talks to a model server.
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
from model_backends import BackendError  # noqa: E402


# Every role, none chosen. Planner and Hard questions joined Chat, Image questions and Code on 2026-12-14.
NO_ROLES = dict.fromkeys(study_chat.ENGINE_ROLES)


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
        self.assertEqual(settings, {"roles": dict.fromkeys(study_chat.ENGINE_ROLES), "keep_loaded": [],
                                    "damaged": False, "preferred": {role: [] for role in study_chat.ENGINE_ROLES}})

    def test_saved_choices_come_back(self):
        study_chat.save_engine_settings({"roles": {"chat": "maker/alpha-12b", "image": "maker/alpha-12b",
                                                   "code": None},
                                         "keep_loaded": ["maker/beta-3b", "maker/beta-3b"]})
        settings = study_chat.load_engine_settings()
        self.assertEqual(settings["roles"], {**NO_ROLES, "chat": "maker/alpha-12b", "image": "maker/alpha-12b"})
        self.assertEqual(settings["keep_loaded"], ["maker/beta-3b"])
        self.assertFalse(settings["damaged"])
        self.assertEqual(list(self.file.parent.glob(".*saving")), [])   # no temporary file left behind

    def test_damaged_file_is_reported_not_trusted(self):
        for content in ("{not json", "[1, 2]", '"text"'):
            with self.subTest(content=content):
                self.file.write_text(content, encoding="utf-8")
                settings = study_chat.load_engine_settings()
                self.assertTrue(settings["damaged"])
                self.assertEqual(settings["roles"], NO_ROLES)

    def test_invalid_entries_are_ignored(self):
        self.file.write_text(json.dumps({
            "roles": {"chat": 7, "image": "", "code": "maker/alpha-12b", "other": "maker/x"},
            "keep_loaded": ["maker/beta-3b", 5, "", None]}), encoding="utf-8")
        settings = study_chat.load_engine_settings()
        self.assertEqual(settings["roles"], {**NO_ROLES, "code": "maker/alpha-12b"})
        self.assertEqual(settings["keep_loaded"], ["maker/beta-3b"])
        self.assertFalse(settings["damaged"])

    def test_settings_file_is_kept_out_of_git(self):
        lines = (PROJECT / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertIn("/engine.json", lines)


def model(key, name, *, vision=False, tools=False, state="not-loaded"):
    """A model entry in the shape every backend returns."""
    return {"id": key, "name": name, "vision": vision, "tools": tools, "size": 1_000_000_000,
            "params": None, "quantization": None, "max_context": None, "context": None, "state": state}


ALPHA = model("maker/alpha-12b", "Alpha 12B", vision=True, tools=True, state="loaded")
BETA = model("maker/beta-3b", "Beta 3B")
GAMMA = model("maker/gamma-7b", "Gamma 7B", state="loading")


class FakeBackend:
    """The backend interface with made-up models. Records every call; changing calls are listed."""

    id, name = "fake", "Fake Runtime"

    def __init__(self, models=(ALPHA, BETA, GAMMA), online=True, extra=None):
        self.models = [dict(item) for item in models]
        self.online, self.extra = online, {"other_models": 1} if extra is None else extra
        self.calls = []
        self.stuck = set()        # models that stay loaded after eject
        self.load_error = None    # a BackendError that load raises

    def find(self, model_id):
        return next(item for item in self.models if item["id"] == model_id)

    def set_states(self, states):
        for item in self.models:
            item["state"] = states.get(item["id"], "not-loaded")

    def list_models(self):
        self.calls.append(("list_models",))
        if not self.online:
            raise BackendError("Fake Runtime didn't answer.")
        return [dict(item) for item in self.models], dict(self.extra)

    def states(self):
        self.calls.append(("states",))
        return {item["id"]: item["state"] for item in self.models}

    def load(self, model_id):
        self.calls.append(("load", model_id))
        if self.load_error:
            raise self.load_error
        self.find(model_id)["state"] = "loaded"
        return model_id

    def wait_until_loaded(self, model_id):
        self.calls.append(("wait", model_id))
        self.find(model_id)["state"] = "loaded"
        return model_id

    def eject(self, model_id):
        self.calls.append(("eject", model_id))
        if model_id not in self.stuck:
            self.find(model_id)["state"] = "not-loaded"
        return 1

    def changes(self):
        return [call for call in self.calls if call[0] in ("load", "eject", "wait")]


class EngineCase(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="spectre-engine-test-")
        self.file = Path(self._temp.name) / "engine.json"
        patch = mock.patch.object(study_chat, "ENGINE_FILE", self.file)
        patch.start()
        self.addCleanup(patch.stop)

    def tearDown(self):
        self._temp.cleanup()

    def backend(self, states=None, **options):
        fake = FakeBackend(**options)
        if states is not None:
            fake.set_states(states)
        patch = mock.patch.object(study_chat, "BACKEND", fake)
        patch.start()
        self.addCleanup(patch.stop)
        return fake

    def save(self, roles=None, keep=()):
        study_chat.save_engine_settings({"roles": {"chat": None, "image": None, "code": None, **(roles or {})},
                                         "keep_loaded": list(keep)})


class EngineCatalog(EngineCase):
    def test_models_come_from_the_backend_as_reported(self):
        self.backend()
        models, extra = study_chat.engine_models()
        self.assertEqual(models, [{**ALPHA, "keep_loaded": False}, {**BETA, "keep_loaded": False},
                                  {**GAMMA, "keep_loaded": False}])
        self.assertEqual(extra, {"other_models": 1})

    def test_keep_loaded_is_marked(self):
        self.save(keep=["maker/beta-3b"])
        self.backend()
        self.assertEqual([item["id"] for item in study_chat.engine_models()[0] if item["keep_loaded"]],
                         ["maker/beta-3b"])

    def test_backend_errors_become_app_errors(self):
        self.backend(online=False)
        with self.assertRaises(study_chat.AppError) as caught:
            study_chat.engine_models()
        self.assertEqual(str(caught.exception), "Fake Runtime didn't answer.")

    def test_status_names_the_backend(self):
        self.backend()
        status = study_chat.engine_status()
        self.assertEqual(status["backend"], {"id": "fake", "name": "Fake Runtime", "online": True})
        self.assertEqual(status["extra"], {"other_models": 1})

    def test_catalog_only_reads(self):
        fake = self.backend()
        study_chat.engine_status()
        self.assertEqual(fake.changes(), [])
        self.assertFalse(self.file.exists())   # reading never creates or rewrites the settings file


class EngineRoles(EngineCase):
    def roles(self):
        return study_chat.engine_status()["roles"]

    def test_saved_choices_are_used(self):
        self.save({"chat": "maker/beta-3b", "image": "maker/alpha-12b", "code": "maker/beta-3b"})
        self.backend()
        self.assertEqual({role: (value["model"], value["source"]) for role, value in self.roles().items()},
                         {"chat": ("maker/beta-3b", "saved"), "image": ("maker/alpha-12b", "saved"),
                          "code": ("maker/beta-3b", "saved"),
                          # Planner and Hard questions (2026-12-14) have no saved choice here.
                          "planner": ("maker/alpha-12b", "loaded"), "hard": ("maker/alpha-12b", "loaded")})

    def test_nothing_saved_uses_the_one_loaded_model(self):
        self.backend()
        self.assertEqual({role: (value["model"], value["source"]) for role, value in self.roles().items()},
                         {role: ("maker/alpha-12b", "loaded") for role in study_chat.ENGINE_ROLES})

    def test_several_or_no_loaded_models_ask_to_choose(self):
        for states in ({"maker/alpha-12b": "loaded", "maker/beta-3b": "loaded"},
                       {"maker/alpha-12b": "not-loaded", "maker/beta-3b": "not-loaded"}):
            with self.subTest(states=states):
                self.backend(states=states)
                self.assertEqual({value["source"] for value in self.roles().values()}, {"choose"})

    def test_a_loading_model_is_not_counted_as_loaded(self):
        self.backend(states={"maker/gamma-7b": "loading"})
        self.assertEqual({value["source"] for value in self.roles().values()}, {"choose"})

    def test_keep_loaded_models_are_not_counted(self):
        self.save(keep=["maker/beta-3b"])
        self.backend(states={"maker/alpha-12b": "loaded", "maker/beta-3b": "loaded"})
        self.assertEqual(self.roles()["chat"], {"model": "maker/alpha-12b", "source": "loaded", "note": None})

    def test_image_role_needs_vision(self):
        self.save({"image": "maker/beta-3b"})
        self.backend(states={"maker/beta-3b": "loaded"})
        self.assertEqual(self.roles()["image"], {"model": None, "source": "choose", "note": "no-vision"})
        self.assertEqual(self.roles()["chat"]["model"], "maker/beta-3b")   # chat has no such need

    def test_uninstalled_choice_is_noted(self):
        self.save({"chat": "maker/removed-9b"})
        self.backend()
        self.assertEqual(self.roles()["chat"], {"model": "maker/alpha-12b", "source": "loaded", "note": "not-installed"})

    def test_offline_keeps_saved_choices_unchecked(self):
        self.save({"chat": "maker/alpha-12b"})
        self.backend(online=False)
        status = study_chat.engine_status()
        self.assertEqual(status["backend"], {"id": "fake", "name": "Fake Runtime", "online": False})
        self.assertEqual((status["models"], status["extra"]), ([], {}))
        self.assertEqual(status["roles"]["chat"], {"model": "maker/alpha-12b", "source": "saved", "note": None})
        self.assertEqual(status["roles"]["code"]["source"], "choose")

    def test_embedder_is_reported_from_its_settings(self):
        self.backend()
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
        self.backend()
        self.assertTrue(study_chat.WORK.acquire(blocking=False))
        try:
            sent = self.post("/api/engine")
        finally:
            study_chat.WORK.release()
        self.assertEqual(sent["status"], 200)
        self.assertEqual(len(sent["value"]["models"]), 3)

    def test_route_needs_the_page_token(self):
        fake = self.backend()
        sent = self.post("/api/engine", token="not-the-page-token")
        self.assertEqual(sent["status"], 403)
        self.assertEqual(fake.calls, [])   # refused before asking the backend anything


class EngineChoices(EngineRoute):
    def saved(self):
        return json.loads(self.file.read_text(encoding="utf-8"))

    def choose(self, path, **body):
        return self.post(path, json.dumps(body).encode("utf-8"))

    def test_role_is_saved_and_nothing_is_loaded(self):
        fake = self.backend()
        sent = self.choose("/api/engine-role", role="code", model="maker/beta-3b")
        self.assertEqual(sent["status"], 200)
        self.assertEqual(self.saved()["roles"]["code"], "maker/beta-3b")
        self.assertEqual(sent["value"]["roles"]["code"], {"model": "maker/beta-3b", "source": "saved", "note": None})
        self.assertEqual(fake.changes(), [])

    def test_other_roles_are_kept(self):
        self.save({"chat": "maker/alpha-12b", "image": "maker/alpha-12b"}, keep=["maker/beta-3b"])
        self.backend()
        self.choose("/api/engine-role", role="code", model="maker/gamma-7b")
        self.assertEqual(self.saved(), {"roles": {**NO_ROLES, "chat": "maker/alpha-12b", "image": "maker/alpha-12b",
                                                  "code": "maker/gamma-7b"}, "keep_loaded": ["maker/beta-3b"],
                                        "preferred": {role: [] for role in study_chat.ENGINE_ROLES}})

    def test_bad_choices_are_refused_and_nothing_is_saved(self):
        self.backend()
        cases = [({"role": "image", "model": "maker/beta-3b"}, "doesn't report vision"),
                 ({"role": "chat", "model": "maker/removed-9b"}, "isn't installed in Fake Runtime"),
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
        self.backend()
        sent = self.choose("/api/engine-keep", model="maker/beta-3b", keep=True)
        self.assertEqual(sent["status"], 200)
        self.assertEqual(self.saved()["keep_loaded"], ["maker/beta-3b"])
        self.assertTrue({m["id"]: m for m in sent["value"]["models"]}["maker/beta-3b"]["keep_loaded"])
        self.choose("/api/engine-keep", model="maker/beta-3b", keep=True)   # twice is still once
        self.assertEqual(self.saved()["keep_loaded"], ["maker/beta-3b"])
        self.choose("/api/engine-keep", model="maker/beta-3b", keep=False)
        self.assertEqual(self.saved()["keep_loaded"], [])

    def test_keep_loaded_refuses_bad_input(self):
        self.backend()
        for body in ({"model": "maker/removed-9b", "keep": True}, {"model": "maker/beta-3b", "keep": "yes"},
                     {"model": None, "keep": True}):
            with self.subTest(body=body):
                self.assertEqual(self.choose("/api/engine-keep", **body)["status"], 400)
        self.assertFalse(self.file.exists())

    def test_a_new_chat_default_ends_the_sidebars_session_choice(self):
        # E4: saving Chat's default on the Engine page takes effect at once.
        self.backend()
        with mock.patch.object(study_chat, "CHAT_CHOICE", "maker/gamma-7b"):
            self.assertEqual(study_chat.engine_status()["chat_choice"], "maker/gamma-7b")   # shown on Engine
        for role, kept in (("code", "maker/gamma-7b"), ("image", "maker/gamma-7b"), ("chat", None)):
            with self.subTest(role=role), mock.patch.object(study_chat, "CHAT_CHOICE", "maker/gamma-7b"):
                sent = self.choose("/api/engine-role", role=role, model="maker/alpha-12b")
                self.assertEqual(sent["status"], 200, sent)
                self.assertEqual(study_chat.CHAT_CHOICE, kept)
        with mock.patch.object(study_chat, "CHAT_CHOICE", "maker/gamma-7b"):
            self.choose("/api/engine-role", role="chat", model="maker/removed-9b")   # refused
            self.assertEqual(study_chat.CHAT_CHOICE, "maker/gamma-7b", "a refused choice still cleared it")

    def test_choices_need_the_backend(self):
        self.backend(online=False)
        sent = self.choose("/api/engine-role", role="chat", model="maker/alpha-12b")
        self.assertEqual(sent["status"], 400)
        self.assertFalse(self.file.exists())

    def test_save_failure_is_reported(self):
        self.backend()
        with mock.patch("index_report.write_report", side_effect=PermissionError("locked")), \
                mock.patch("traceback.print_exc"):
            sent = self.choose("/api/engine-role", role="chat", model="maker/alpha-12b")
        self.assertEqual(sent["status"], 500)
        self.assertIn("couldn't save", sent["value"]["error"])

    def test_choices_answer_while_other_work_runs(self):
        self.backend()
        self.assertTrue(study_chat.WORK.acquire(blocking=False))
        try:
            sent = self.choose("/api/engine-role", role="chat", model="maker/alpha-12b")
        finally:
            study_chat.WORK.release()
        self.assertEqual(sent["status"], 200)


DELTA = model("maker/delta-1b", "Delta 1B", state="loaded")


class AskFirstLoading(EngineChoices):
    """Loading and ejecting happen only through these routes, after the user confirms."""

    def plan(self, model_id):
        sent = self.choose("/api/model-plan", model=model_id)
        self.assertEqual(sent["status"], 200, sent)
        return sent["value"]

    def test_plan_lists_other_loaded_models_and_only_reads(self):
        self.save({"chat": "maker/alpha-12b", "image": "maker/alpha-12b"}, keep=["maker/delta-1b"])
        fake = self.backend(models=(ALPHA, BETA, GAMMA, DELTA))
        plan = self.plan("maker/beta-3b")
        self.assertEqual(plan["model"], {"id": "maker/beta-3b", "name": "Beta 3B", "size": 1_000_000_000,
                                         "state": "not-loaded", "roles": []})
        self.assertEqual(plan["unload"], [
            {"id": "maker/alpha-12b", "name": "Alpha 12B", "size": 1_000_000_000, "state": "loaded",
             # Code, Planner and Hard questions aren't saved, so they use the one loaded model
             # (delta is "Keep loaded").
             "roles": ["Chat", "Image questions", "Code assistant", "Planner", "Hard questions"], "checked": True},
            {"id": "maker/delta-1b", "name": "Delta 1B", "size": 1_000_000_000, "state": "loaded",
             "roles": [], "checked": False}])   # "Keep loaded" starts unchecked; gamma is only loading
        self.assertEqual(fake.changes(), [])

    def test_plan_answers_while_other_work_runs(self):
        self.backend()
        self.assertTrue(study_chat.WORK.acquire(blocking=False))
        try:
            sent = self.choose("/api/model-plan", model="maker/beta-3b")
        finally:
            study_chat.WORK.release()
        self.assertEqual(sent["status"], 200)

    def test_plan_refuses_unknown_models(self):
        self.backend()
        for model_id in ("maker/removed-9b", "", 7, None):
            with self.subTest(model=model_id):
                self.assertEqual(self.choose("/api/model-plan", model=model_id)["status"], 400)

    def test_load_unloads_exactly_the_confirmed_models_first(self):
        fake = self.backend(models=(ALPHA, BETA, DELTA))
        sent = self.choose("/api/model-load", model="maker/beta-3b", unload=["maker/alpha-12b"])
        self.assertEqual(sent["status"], 200, sent)
        self.assertEqual(fake.changes(), [("eject", "maker/alpha-12b"), ("load", "maker/beta-3b")])
        states = {item["id"]: item["state"] for item in sent["value"]["models"]}
        self.assertEqual(states, {"maker/alpha-12b": "not-loaded", "maker/beta-3b": "loaded",
                                  "maker/delta-1b": "loaded"})   # not confirmed, so left loaded

    def test_load_can_keep_everything_else_loaded(self):
        fake = self.backend(models=(ALPHA, BETA))
        self.assertEqual(self.choose("/api/model-load", model="maker/beta-3b", unload=[])["status"], 200)
        self.assertEqual(fake.changes(), [("load", "maker/beta-3b")])

    def test_unloading_a_model_that_is_not_loaded_is_refused(self):
        fake = self.backend(models=(ALPHA, BETA, GAMMA))
        for unload in (["maker/gamma-7b"], ["maker/beta-3b"], ["maker/removed-9b"]):
            with self.subTest(unload=unload):
                sent = self.choose("/api/model-load", model="maker/beta-3b", unload=unload)
                self.assertEqual(sent["status"], 400)
                self.assertIn("isn't loaded any more", sent["value"]["error"])
        self.assertEqual(fake.changes(), [])

    def test_a_model_that_stays_loaded_stops_the_load(self):
        fake = self.backend(models=(ALPHA, BETA))
        fake.stuck.add("maker/alpha-12b")
        sent = self.choose("/api/model-load", model="maker/beta-3b", unload=["maker/alpha-12b"])
        self.assertEqual(sent["status"], 400)
        self.assertIn("Alpha 12B is still loaded", sent["value"]["error"])
        self.assertEqual(fake.changes(), [("eject", "maker/alpha-12b")])   # no load was attempted

    def test_backend_load_errors_are_reported(self):
        fake = self.backend(models=(ALPHA, BETA))
        fake.load_error = BackendError("Fake Runtime couldn't manage the model (HTTP 500).")
        sent = self.choose("/api/model-load", model="maker/beta-3b", unload=[])
        self.assertEqual(sent["status"], 400)
        self.assertIn("HTTP 500", sent["value"]["error"])

    def test_already_loaded_model_changes_nothing(self):
        fake = self.backend()
        self.assertEqual(self.choose("/api/model-load", model="maker/alpha-12b", unload=[])["status"], 200)
        self.assertEqual(fake.changes(), [])

    def test_a_loading_model_is_waited_for_not_loaded_again(self):
        fake = self.backend()
        self.assertEqual(self.choose("/api/model-load", model="maker/gamma-7b", unload=[])["status"], 200)
        self.assertEqual(fake.changes(), [("wait", "maker/gamma-7b")])

    def test_load_input_is_checked(self):
        fake = self.backend()
        for body in ({"model": "maker/beta-3b"}, {"model": "maker/beta-3b", "unload": "maker/alpha-12b"},
                     {"model": "maker/beta-3b", "unload": [1]}, {"model": "maker/removed-9b", "unload": []},
                     {"model": "maker/beta-3b", "unload": ["maker/alpha-12b"] * 51}):
            with self.subTest(body=str(body)[:60]):
                self.assertEqual(self.choose("/api/model-load", **body)["status"], 400)
        self.assertEqual(fake.changes(), [])

    def test_eject_unloads_one_model(self):
        fake = self.backend()
        sent = self.choose("/api/model-eject", model="maker/alpha-12b")
        self.assertEqual(sent["status"], 200)
        self.assertEqual(fake.changes(), [("eject", "maker/alpha-12b")])
        self.assertEqual({item["id"]: item["state"] for item in sent["value"]["models"]}["maker/alpha-12b"],
                         "not-loaded")

    def test_eject_refuses_unknown_models(self):
        fake = self.backend()
        self.assertEqual(self.choose("/api/model-eject", model="maker/removed-9b")["status"], 400)
        self.assertEqual(fake.changes(), [])

    def test_load_and_eject_wait_for_other_work(self):
        fake = self.backend(models=(ALPHA, BETA))
        self.assertTrue(study_chat.WORK.acquire(blocking=False))
        try:
            with mock.patch("builtins.print"):
                loading = self.choose("/api/model-load", model="maker/beta-3b", unload=["maker/alpha-12b"])
                ejecting = self.choose("/api/model-eject", model="maker/alpha-12b")
        finally:
            study_chat.WORK.release()
        self.assertEqual((loading["status"], ejecting["status"]), (409, 409))
        self.assertEqual(fake.changes(), [])

    def test_reading_routes_never_load(self):
        fake = self.backend(models=(ALPHA, BETA))
        for path, body in (("/api/engine", {}), ("/api/model-plan", {"model": "maker/beta-3b"}),
                           ("/api/engine-role", {"role": "chat", "model": "maker/beta-3b"}),
                           ("/api/engine-keep", {"model": "maker/beta-3b", "keep": True})):
            self.choose(path, **body)
        self.assertEqual(fake.changes(), [])


if __name__ == "__main__":
    unittest.main()
