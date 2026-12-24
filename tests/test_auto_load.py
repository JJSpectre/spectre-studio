"""Automatic models M3 (user, 2026-12-14): a role set to Automatic loads its model when a question needs it.

AGENTS.md rule 5: it says which model it's loading and why, never ejects a "Keep loaded" model, and never
loads more than fits. A role set to a specific model still asks first. A fake backend; nothing talks to
LM Studio.
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import study_chat  # noqa: E402
from model_backends import BackendError  # noqa: E402
from test_chat_models import ChatFake  # noqa: E402
from test_engine import EngineCase  # noqa: E402

GB = 1_000_000_000


def entry(key, name, size, *, vision=True, tools=True):
    return {"id": key, "name": name, "vision": vision, "tools": tools, "size": size * GB, "params": None,
            "quantization": None, "max_context": None, "context": None, "state": "not-loaded"}


INKLING = entry("maker/inkling", "Inkling", 18)
GEMMA = entry("maker/gemma", "Gemma", 6)
FLINT = entry("maker/flint", "Flint", 24, vision=False)
CODER = entry("maker/coder", "Coder", 2, vision=False, tools=False)


class LoadingFake(ChatFake):
    """Records what the page's live status said while each model loaded."""

    def __init__(self, *args, **options):
        super().__init__(*args, **options)
        self.said = []

    def load(self, model_id):
        self.said.append(dict(study_chat.LIVE))
        return super().load(model_id)


class AutoCase(EngineCase):
    def setUp(self):
        super().setUp()
        for name, value in (("ensure_lm", lambda: None), ("automatic_memory", lambda: (32 * GB, 32 * GB, None)),
                            ("CHAT_CHOICE", None)):
            patch = mock.patch.object(study_chat, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        study_chat.LIVE.clear()
        self.addCleanup(study_chat.LIVE.clear)

    def fake(self, loaded=(), roles=None, keep=(), preferred=None):
        study_chat.save_engine_settings({
            "roles": {**dict.fromkeys(study_chat.ENGINE_ROLES), **(roles or {})}, "keep_loaded": list(keep),
            "preferred": {role: list((preferred or {}).get(role, [])) for role in study_chat.ENGINE_ROLES}})
        fake = LoadingFake(models=(INKLING, GEMMA, FLINT, CODER))
        fake.set_states({key: "loaded" for key in loaded})
        patch = mock.patch.object(study_chat, "BACKEND", fake)
        patch.start()
        self.addCleanup(patch.stop)
        return fake


class LoadsWhenAutomatic(AutoCase):
    def test_nothing_loaded_loads_the_first_preferred_model_and_says_so(self):
        fake = self.fake(roles={"chat": "auto"}, preferred={"chat": ["maker/inkling", "maker/gemma"]})
        found = study_chat.answer_model("chat")
        self.assertEqual(found["id"], "maker/inkling")
        self.assertEqual(fake.changes(), [("load", "maker/inkling")])
        self.assertIn("Loading Inkling for Chat", fake.said[0]["detail"])

    def test_a_loaded_first_choice_is_used_with_no_loading(self):
        fake = self.fake(loaded=["maker/inkling", "maker/gemma"], roles={"chat": "auto"},
                         preferred={"chat": ["maker/inkling", "maker/gemma"]})
        self.assertEqual(study_chat.answer_model("chat")["id"], "maker/inkling")
        self.assertEqual(fake.changes(), [])

    def test_the_first_choice_is_loaded_even_when_a_lower_one_is_loaded(self):
        fake = self.fake(loaded=["maker/gemma"], roles={"chat": "auto"},
                         preferred={"chat": ["maker/inkling", "maker/gemma"]})
        self.assertEqual(study_chat.answer_model("chat")["id"], "maker/inkling")
        self.assertEqual(fake.changes(), [("load", "maker/inkling")])   # 6 + 18 fits in 32: Gemma stays

    def test_it_unloads_only_what_is_needed_and_never_a_keep_loaded_model(self):
        fake = self.fake(loaded=["maker/flint", "maker/coder", "maker/gemma"], roles={"chat": "auto"},
                         keep=["maker/coder"], preferred={"chat": ["maker/inkling"]})
        # 32 GB: 24 + 2 + 6 loaded leaves 0, so Inkling (18) needs Flint (the largest) out, and only Flint.
        study_chat.answer_model("chat")
        self.assertEqual(fake.changes(), [("eject", "maker/flint"), ("load", "maker/inkling")])
        self.assertIn("unloading Flint to make room", fake.said[0]["detail"])

    def test_an_image_question_loads_a_model_that_can_read_images(self):
        fake = self.fake(loaded=["maker/flint"], roles={"chat": "auto"},
                         preferred={"chat": ["maker/flint", "maker/gemma"]})
        found = study_chat.answer_model("chat", need_vision=True)
        self.assertEqual(found["id"], "maker/gemma")
        self.assertEqual(fake.changes(), [("load", "maker/gemma")])

    def test_code_without_its_own_choice_follows_an_automatic_chat(self):
        fake = self.fake(roles={"chat": "auto"}, preferred={"chat": ["maker/gemma"]})
        self.assertEqual(study_chat.answer_model("code")["id"], "maker/gemma")
        self.assertEqual(fake.changes(), [("load", "maker/gemma")])

    def test_an_automatic_code_role_uses_its_own_list(self):
        fake = self.fake(roles={"chat": "maker/gemma", "code": "auto"}, preferred={"code": ["maker/flint"]})
        self.assertEqual(study_chat.answer_model("code")["id"], "maker/flint")
        self.assertEqual(fake.changes(), [("load", "maker/flint")])

    def test_a_failed_load_is_reported(self):
        fake = self.fake(roles={"chat": "auto"}, preferred={"chat": ["maker/inkling"]})
        fake.load_error = BackendError("out of memory")
        with self.assertRaisesRegex(study_chat.AppError, "Couldn't load Inkling for Chat: out of memory"):
            study_chat.answer_model("chat")
        self.assertEqual(study_chat.LIVE.get("detail", ""), "")   # the loading line doesn't stay up

    def test_a_model_that_stays_loaded_after_unloading_stops_the_load(self):
        fake = self.fake(loaded=["maker/flint", "maker/gemma"], roles={"chat": "auto"},
                         preferred={"chat": ["maker/inkling"]})
        fake.stuck.add("maker/flint")
        with self.assertRaisesRegex(study_chat.AppError, "Flint is still loaded"):
            study_chat.answer_model("chat")
        self.assertNotIn(("load", "maker/inkling"), fake.changes())


class StillAsksWhenChosen(AutoCase):
    def test_a_specific_model_still_asks_first(self):
        fake = self.fake(roles={"chat": "maker/inkling"}, preferred={"chat": ["maker/gemma"]})
        with self.assertRaises(study_chat.ModelNotLoaded):
            study_chat.answer_model("chat")
        self.assertEqual(fake.changes(), [])

    def test_a_model_picked_for_this_session_still_asks_first(self):
        fake = self.fake(roles={"chat": "auto"}, preferred={"chat": ["maker/gemma"]})
        with mock.patch.object(study_chat, "CHAT_CHOICE", "maker/inkling"):
            with self.assertRaises(study_chat.ModelNotLoaded):
                study_chat.answer_model("chat", study_chat.CHAT_CHOICE)
        self.assertEqual(fake.changes(), [])


class Memory(unittest.TestCase):
    def test_memory_is_video_memory_and_ram_less_what_windows_and_the_app_need(self):
        cards = {"adapters": [{"total": 20 * GB}, {"total": 12 * GB}]}
        with mock.patch("gpu_meter.snapshot", return_value=cards), \
                mock.patch.object(study_chat, "total_ram", return_value=32 * GB):
            self.assertEqual(study_chat.model_memory(),
                             32 * GB - study_chat.VRAM_RESERVE + 32 * GB - study_chat.RAM_RESERVE)

    def test_unknown_memory_is_none(self):
        with mock.patch("gpu_meter.snapshot", return_value={"error": "GPU readings unavailable"}), \
                mock.patch.object(study_chat, "total_ram", return_value=32 * GB):
            self.assertIsNone(study_chat.model_memory())
        with mock.patch("gpu_meter.snapshot", return_value={"adapters": [{"total": 20 * GB}]}), \
                mock.patch.object(study_chat, "total_ram", return_value=None):
            self.assertIsNone(study_chat.model_memory())


if __name__ == "__main__":
    unittest.main()
