"""Which model answers a question (Engine phase 1, E3b).

Run from the project folder:  python -m unittest discover -s tests -v
A fake backend with made-up models (rule 10). Nothing here talks to LM Studio, and the
resolver must never load or eject anything: every test checks that no change was made.
"""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import study_chat  # noqa: E402
from test_engine import EngineCase, FakeBackend, model  # noqa: E402

# vision and tools: True or False when the backend reports them, None when it doesn't.
SEEING = model("maker/seeing-9b", "Seeing 9B", vision=True, tools=False)
TOOLED = model("maker/tooled-8b", "Tooled 8B", vision=False, tools=True)
VAGUE = model("maker/vague-4b", "Vague 4B", vision=None, tools=None)
KEEPER = model("maker/keeper-1b", "Keeper 1B")


class ChatFake(FakeBackend):
    """Adds the chat ids each loaded model answers on."""

    def instances(self, model_id):
        self.calls.append(("instances", model_id))
        return [model_id + ":1"] if self.find(model_id)["state"] == "loaded" else []


class AnswerModelCase(EngineCase):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(study_chat, "ensure_lm", lambda: None)
        patch.start()
        self.addCleanup(patch.stop)

    def fake(self, loaded=(), loading=(), keep=(), roles=None):
        self.save(roles, keep)
        fake = ChatFake(models=(SEEING, TOOLED, VAGUE, KEEPER))
        fake.set_states({**{key: "loaded" for key in loaded}, **{key: "loading" for key in loading}})
        patch = mock.patch.object(study_chat, "BACKEND", fake)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(lambda: self.assertEqual(fake.changes(), [], "the resolver loaded or ejected a model"))
        return fake

    def stops(self, *args, **options):
        with self.assertRaises(study_chat.AppError) as caught:
            study_chat.answer_model(*args, **options)
        return str(caught.exception)


class ExplicitChoiceComesFirst(AnswerModelCase):
    def test_the_session_choice_is_used_over_the_saved_default(self):
        self.fake(loaded=["maker/tooled-8b", "maker/seeing-9b"], roles={"chat": "maker/seeing-9b"})
        found = study_chat.answer_model("chat", choice="maker/tooled-8b")
        self.assertEqual((found["id"], found["instance"], found["name"]),
                         ("maker/tooled-8b", "maker/tooled-8b:1", "Tooled 8B"))

    def test_the_saved_default_is_used_without_a_session_choice(self):
        self.fake(loaded=["maker/tooled-8b", "maker/seeing-9b"], roles={"chat": "maker/seeing-9b"})
        self.assertEqual(study_chat.answer_model("chat")["id"], "maker/seeing-9b")

    def test_an_unloaded_session_choice_is_named_and_stops(self):
        self.fake(loaded=["maker/tooled-8b"])
        message = self.stops("chat", choice="maker/seeing-9b")
        self.assertIn("Seeing 9B isn't loaded", message)

    def test_an_unloaded_saved_default_is_named_and_stops_even_with_another_model_loaded(self):
        self.fake(loaded=["maker/tooled-8b"], roles={"chat": "maker/seeing-9b"})
        self.assertIn("Seeing 9B isn't loaded", self.stops("chat"))

    def test_a_loading_model_says_so(self):
        self.fake(loading=["maker/seeing-9b"], roles={"chat": "maker/seeing-9b"})
        self.assertIn("Seeing 9B is still loading", self.stops("chat"))

    def test_an_uninstalled_session_choice_stops(self):
        self.fake(loaded=["maker/tooled-8b"])
        self.assertIn("isn't installed", self.stops("chat", choice="maker/removed-2b"))


class LoadedModelFallback(AnswerModelCase):
    def test_the_one_loaded_model_is_used_when_nothing_was_chosen(self):
        self.fake(loaded=["maker/tooled-8b"])
        self.assertEqual(study_chat.answer_model("chat")["id"], "maker/tooled-8b")

    def test_a_saved_default_that_was_uninstalled_falls_back_to_the_loaded_model(self):
        self.fake(loaded=["maker/tooled-8b"], roles={"chat": "maker/removed-2b"})
        self.assertEqual(study_chat.answer_model("chat")["id"], "maker/tooled-8b")

    def test_keep_loaded_models_are_not_the_fallback(self):
        self.fake(loaded=["maker/keeper-1b"], keep=["maker/keeper-1b"])
        self.assertIn("No model is chosen for Chat", self.stops("chat"))

    def test_several_loaded_models_ask_for_a_choice(self):
        self.fake(loaded=["maker/tooled-8b", "maker/seeing-9b"])
        stop = self.stops("code")
        self.assertIn("No model is chosen for Code assistant", stop)
        self.assertTrue(stop.endswith("Choose one on the Engine page."), stop)   # E4

    def test_the_code_role_has_its_own_default(self):
        self.fake(loaded=["maker/tooled-8b", "maker/seeing-9b"], roles={"code": "maker/tooled-8b"})
        found = study_chat.answer_model("code")
        self.assertEqual((found["id"], found["role"]), ("maker/tooled-8b", "code"))


class ImageQuestions(AnswerModelCase):
    def test_a_chat_model_with_vision_answers_the_image(self):
        self.fake(loaded=["maker/seeing-9b", "maker/tooled-8b"], roles={"chat": "maker/seeing-9b",
                                                                         "image": "maker/tooled-8b"})
        found = study_chat.answer_model("chat", need_vision=True)
        self.assertEqual((found["id"], found["role"]), ("maker/seeing-9b", "chat"))

    def test_without_vision_the_image_role_answers(self):
        self.fake(loaded=["maker/seeing-9b", "maker/tooled-8b"], roles={"chat": "maker/tooled-8b",
                                                                         "image": "maker/seeing-9b"})
        found = study_chat.answer_model("chat", need_vision=True)
        self.assertEqual((found["id"], found["instance"], found["role"]),
                         ("maker/seeing-9b", "maker/seeing-9b:1", "image"))

    def test_an_unloaded_image_model_is_named_and_stops(self):
        self.fake(loaded=["maker/tooled-8b"], roles={"chat": "maker/tooled-8b", "image": "maker/seeing-9b"})
        message = self.stops("chat", need_vision=True)
        self.assertIn("Image questions use Seeing 9B, which isn't loaded", message)

    def test_no_vision_model_says_so_and_suggests_one(self):
        self.fake(loaded=["maker/tooled-8b"])
        message = self.stops("chat", need_vision=True)
        self.assertIn("Tooled 8B can't read images", message)
        self.assertIn("model with vision", message)

    def test_unknown_vision_is_not_treated_as_vision(self):
        self.fake(loaded=["maker/vague-4b"])
        message = self.stops("chat", need_vision=True)
        self.assertIn("Vague 4B doesn't say whether it can read images", message)

    def test_unknown_vision_is_never_the_image_role(self):
        self.fake(loaded=["maker/vague-4b"], roles={"image": "maker/vague-4b"})
        roles = study_chat.engine_status()["roles"]
        self.assertEqual(roles["image"], {"model": None, "source": "choose", "note": "no-vision"})


class WhatTheAnswerCanUse(AnswerModelCase):
    def test_tool_use_is_reported_as_yes_no_or_unknown(self):
        self.fake(loaded=["maker/seeing-9b"])
        self.assertIs(study_chat.answer_model("chat", choice="maker/seeing-9b")["tools"], False)
        self.fake(loaded=["maker/vague-4b"])
        found = study_chat.answer_model("chat")
        self.assertIsNone(found["tools"])
        self.assertIsNone(found["vision"])

    def test_one_loaded_copy_is_chosen(self):
        fake = self.fake(loaded=["maker/tooled-8b"])
        found = study_chat.answer_model("chat")
        self.assertEqual(found["instance"], "maker/tooled-8b:1")
        self.assertEqual([call for call in fake.calls if call[0] == "instances"], [("instances", "maker/tooled-8b")])


if __name__ == "__main__":
    unittest.main()
