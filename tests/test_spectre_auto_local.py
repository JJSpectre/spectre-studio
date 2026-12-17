"""First local Spectre Auto acceptance checks with fake models."""

import study_chat
from test_auto_load import AutoCase


class FirstLocalSpectreAuto(AutoCase):
    def setUp(self):
        super().setUp()
        self.backend = self.fake(
            loaded=["maker/flint", "maker/gemma"],
            roles={"chat": "maker/flint"},
        )

    def test_explicit_auto_uses_the_loaded_vision_model_for_an_image_turn(self):
        request = {"question": "Explain the attached diagram.", "model_mode": "auto"}
        try:
            chosen = study_chat.question_model(request, need_vision=True)
        except study_chat.AppError as error:
            self.fail(f"Spectre Auto should use the loaded vision model. Current behavior: {error}")

        self.assertEqual(chosen["id"], "maker/gemma")
        self.assertIs(chosen["vision"], True)
        self.assertEqual(self.backend.changes(), [])
        self.assertEqual(study_chat.load_engine_settings()["roles"]["chat"], "maker/flint")

    def test_explicit_auto_does_not_use_reserved_models_or_load_an_unloaded_model(self):
        backend = self.fake(
            loaded=["maker/flint", "maker/gemma"],
            roles={"chat": "maker/flint", "image": "auto"},
            keep=["maker/gemma"],
            preferred={"image": ["maker/inkling"]},
        )
        request = {"question": "Explain the attached diagram.", "model_mode": "auto"}

        with self.assertRaisesRegex(study_chat.AppError, "eligible loaded model with vision"):
            study_chat.question_model(request, need_vision=True)

        self.assertEqual(backend.changes(), [])

    def test_existing_manual_chat_choice_is_still_used_for_text(self):
        chosen = study_chat.question_model({"question": "Summarize this note."})
        self.assertEqual(chosen["id"], "maker/flint")
        self.assertEqual(self.backend.changes(), [])
