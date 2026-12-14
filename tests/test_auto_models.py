"""Automatic models M1 (user, 2026-12-14): Automatic as a role choice, Planner and Hard questions roles, and a
preferred order of models for each role, saved in engine.json. Saving loads and unloads nothing."""
import json
from unittest import mock

import test_engine
import study_chat

ROLES = ("chat", "image", "code", "planner", "hard")
NONE = dict.fromkeys(ROLES)


class Case(test_engine.EngineCase):
    """test_engine's setup and route helpers, without running test_engine's own tests again."""
    post = test_engine.EngineRoute.post
    saved = test_engine.EngineChoices.saved
    choose = test_engine.EngineChoices.choose


class Settings(Case):
    def test_missing_file_has_every_role_and_no_preferred_models(self):
        settings = study_chat.load_engine_settings()
        self.assertEqual(settings["roles"], NONE)
        self.assertEqual(settings["preferred"], {role: [] for role in ROLES})

    def test_automatic_and_preferred_orders_come_back(self):
        study_chat.save_engine_settings({"roles": {**NONE, "chat": "auto", "planner": "maker/beta-3b"},
                                         "keep_loaded": [],
                                         "preferred": {"chat": ["maker/alpha-12b", "maker/beta-3b"]}})
        settings = study_chat.load_engine_settings()
        self.assertEqual(settings["roles"], {**NONE, "chat": "auto", "planner": "maker/beta-3b"})
        self.assertEqual(settings["preferred"]["chat"], ["maker/alpha-12b", "maker/beta-3b"])
        self.assertEqual(settings["preferred"]["hard"], [])

    def test_invalid_preferred_entries_are_dropped(self):
        self.file.write_text(json.dumps({"roles": {}, "keep_loaded": [], "preferred": {
            "chat": ["maker/alpha-12b", 5, "", "maker/alpha-12b", "maker/beta-3b"],
            "image": "maker/alpha-12b", "other": ["maker/x"],
            "hard": [f"maker/m{n}" for n in range(15)]}}), encoding="utf-8")
        settings = study_chat.load_engine_settings()
        self.assertEqual(settings["preferred"]["chat"], ["maker/alpha-12b", "maker/beta-3b"])
        self.assertEqual(settings["preferred"]["image"], [])
        self.assertNotIn("other", settings["preferred"])
        self.assertEqual(len(settings["preferred"]["hard"]), study_chat.PREFERRED_MAX)
        self.assertFalse(settings["damaged"])


class Choices(Case):
    def test_every_role_can_be_automatic_and_nothing_loads(self):
        fake = self.backend()
        for role in ROLES:
            with self.subTest(role=role):
                sent = self.choose("/api/engine-role", role=role, model="auto")
                self.assertEqual(sent["status"], 200, sent)
                self.assertEqual(self.saved()["roles"][role], "auto")
                self.assertEqual(sent["value"]["roles"][role]["source"], "auto")
        self.assertEqual(fake.changes(), [])

    def test_planner_and_hard_questions_take_any_installed_model(self):
        self.backend()
        for role in ("planner", "hard"):
            sent = self.choose("/api/engine-role", role=role, model="maker/beta-3b")
            self.assertEqual(sent["status"], 200, sent)
            self.assertEqual(self.saved()["roles"][role], "maker/beta-3b")

    def test_preferred_order_is_saved_in_order_and_nothing_loads(self):
        fake = self.backend()
        sent = self.choose("/api/engine-preferred", role="chat", models=["maker/gamma-7b", "maker/alpha-12b"])
        self.assertEqual(sent["status"], 200, sent)
        self.assertEqual(self.saved()["preferred"]["chat"], ["maker/gamma-7b", "maker/alpha-12b"])
        self.assertEqual(sent["value"]["preferred"]["chat"], ["maker/gamma-7b", "maker/alpha-12b"])
        self.assertEqual(self.choose("/api/engine-preferred", role="chat", models=[])["status"], 200)
        self.assertEqual(self.saved()["preferred"]["chat"], [])
        self.assertEqual(fake.changes(), [])

    def test_bad_preferred_orders_are_refused_and_nothing_is_saved(self):
        self.backend()
        self.choose("/api/engine-preferred", role="chat", models=["maker/alpha-12b"])
        cases = [({"role": "chat", "models": ["maker/removed-9b"]}, "isn't installed"),
                 ({"role": "image", "models": ["maker/beta-3b"]}, "doesn't report vision"),
                 ({"role": "chat", "models": "maker/alpha-12b"}, "Choose the models"),
                 ({"role": "chat", "models": ["maker/alpha-12b", "maker/alpha-12b"]}, "only once"),
                 ({"role": "chat", "models": [f"maker/m{n}" for n in range(11)]}, "at most"),
                 ({"role": "admin", "models": []}, "Choose")]
        for body, message in cases:
            with self.subTest(body=body):
                sent = self.choose("/api/engine-preferred", **body)
                self.assertEqual(sent["status"], 400, sent)
                self.assertIn(message, sent["value"]["error"])
        self.assertEqual(self.saved()["preferred"]["chat"], ["maker/alpha-12b"])

    def test_saving_keeps_the_other_settings(self):
        self.save({"chat": "maker/alpha-12b"}, keep=["maker/beta-3b"])
        self.backend()
        self.choose("/api/engine-preferred", role="hard", models=["maker/alpha-12b"])
        self.choose("/api/engine-role", role="hard", model="auto")
        saved = self.saved()
        self.assertEqual(saved["roles"], {**NONE, "chat": "maker/alpha-12b", "hard": "auto"})
        self.assertEqual(saved["keep_loaded"], ["maker/beta-3b"])
        self.assertEqual(saved["preferred"]["hard"], ["maker/alpha-12b"])


class Memory(Case):
    def test_the_engine_page_gets_the_memory_limit(self):
        self.backend()
        with mock.patch.object(study_chat, "model_memory", return_value=54_600_000_000):
            self.assertEqual(study_chat.engine_status()["memory"], {"budget": 54_600_000_000})
        with mock.patch.object(study_chat, "model_memory", return_value=None):
            self.assertEqual(study_chat.engine_status()["memory"], {"budget": None})


class Names(Case):
    def test_new_roles_have_names(self):
        self.assertEqual(study_chat.ROLE_NAMES["planner"], "Planner")
        self.assertEqual(study_chat.ROLE_NAMES["hard"], "Hard questions")
        self.assertEqual(study_chat.ENGINE_ROLES, ROLES)
