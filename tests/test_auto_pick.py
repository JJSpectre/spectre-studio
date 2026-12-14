"""Automatic models M2 (user, 2026-12-14): which model a role set to Automatic uses, and what that would load
and unload. Only decides: pick_model never loads or unloads anything itself."""
import unittest

import study_chat

GB = 1_000_000_000


def model(key, size, *, vision=True, tools=True, state="not-loaded", keep=False):
    return {"id": key, "name": key.title(), "vision": vision, "tools": tools, "size": size * GB, "state": state,
            "keep_loaded": keep}


INKLING = model("inkling", 18)
QWEN = model("qwen", 18)
GEMMA = model("gemma", 6)
BIG = model("big", 37)
FLINT = model("flint", 24, vision=False)
CODER = model("coder", 2, vision=False, tools=False, state="loaded", keep=True)   # another app's autocomplete


def loaded(entry):
    return {**entry, "state": "loaded"}


class Pick(unittest.TestCase):
    def pick(self, role, models, preferred, memory=32 * GB, **need):
        return study_chat.pick_model(role, models, preferred, memory=memory, **need)

    def test_the_first_model_in_the_list_is_used_with_no_wait_when_loaded(self):
        chosen = self.pick("chat", [loaded(INKLING), QWEN, CODER], ["inkling", "qwen"])
        self.assertEqual(chosen, {"model": "inkling", "load": False, "unload": []})

    def test_the_order_wins_over_a_loaded_model_lower_in_the_list(self):
        # Live check 2026-12-14: Hard questions kept using a loaded Inkling (second in its list) and never
        # loaded Qwen4 (first). The order is the user's say: a lower model is used only when the ones above
        # can't do the job or can't fit.
        chosen = self.pick("chat", [loaded(QWEN), INKLING, CODER], ["inkling", "qwen"])
        self.assertEqual(chosen, {"model": "inkling", "load": True, "unload": ["qwen"]})
        chosen = self.pick("hard", [loaded(INKLING), BIG, CODER], ["big", "inkling"], memory=48 * GB)
        self.assertEqual(chosen, {"model": "big", "load": True, "unload": ["inkling"]})

    def test_among_loaded_models_the_preferred_order_wins(self):
        chosen = self.pick("chat", [loaded(GEMMA), loaded(INKLING)], ["inkling", "gemma"])
        self.assertEqual(chosen["model"], "inkling")

    def test_keep_loaded_models_are_never_picked_or_unloaded(self):
        chosen = self.pick("code", [CODER, INKLING], ["coder", "inkling"])
        self.assertEqual(chosen, {"model": "inkling", "load": True, "unload": []})

    def test_the_first_preferred_model_that_fits_is_loaded_next_to_what_is_loaded(self):
        # Inkling is loaded but not in the Planner list, so Gemma loads beside it.
        chosen = self.pick("planner", [loaded(INKLING), GEMMA, CODER], ["gemma"])
        self.assertEqual(chosen, {"model": "gemma", "load": True, "unload": []})
        # Also when Inkling is in the list below Gemma: Gemma fits beside it, so Gemma loads.
        chosen = self.pick("planner", [loaded(INKLING), GEMMA, CODER], ["gemma", "inkling"], background=True)
        self.assertEqual(chosen, {"model": "gemma", "load": True, "unload": []})

    def test_background_work_falls_back_to_a_loaded_model_lower_in_the_list(self):
        # No room for Gemma without unloading, so the background check uses the loaded Inkling.
        chosen = self.pick("planner", [loaded(INKLING), loaded(QWEN), GEMMA], ["gemma", "inkling"], background=True)
        self.assertEqual(chosen, {"model": "inkling", "load": False, "unload": []})

    def test_a_loaded_model_outside_the_list_is_not_used(self):
        chosen = self.pick("chat", [loaded(GEMMA), INKLING], ["inkling"])
        self.assertEqual(chosen, {"model": "inkling", "load": True, "unload": []})

    def test_a_model_that_lacks_what_the_job_needs_is_skipped(self):
        # An image needs vision: Flint is skipped even though it's first and loaded.
        chosen = self.pick("chat", [loaded(FLINT), INKLING], ["flint", "inkling"], vision=True)
        self.assertEqual(chosen, {"model": "inkling", "load": True, "unload": ["flint"]})
        chosen = self.pick("code", [loaded(model("plain", 8, tools=False)), QWEN], ["plain", "qwen"], tools=True)
        self.assertEqual(chosen["model"], "qwen")

    def test_the_image_role_always_needs_vision(self):
        chosen = self.pick("image", [loaded(FLINT), GEMMA], ["flint", "gemma"])
        self.assertEqual(chosen["model"], "gemma")

    def test_unloads_only_what_is_needed_largest_first(self):
        models = [loaded(INKLING), loaded(GEMMA), CODER, model("mid", 14)]
        # 32 GB: 18 + 6 + 2 loaded leaves 6, so 14 GB needs Inkling (the largest) out, not Gemma.
        chosen = self.pick("chat", models, ["mid"])
        self.assertEqual(chosen, {"model": "mid", "load": True, "unload": ["inkling"]})

    def test_a_model_too_big_even_alone_is_skipped(self):
        models = [loaded(INKLING), BIG, QWEN]
        chosen = self.pick("hard", models, ["big", "qwen"], memory=32 * GB)
        self.assertEqual(chosen["model"], "qwen")
        chosen = self.pick("hard", models, ["big", "qwen"], memory=48 * GB)
        self.assertEqual(chosen, {"model": "big", "load": True, "unload": ["inkling"]})

    def test_background_work_never_unloads(self):
        models = [loaded(INKLING), loaded(QWEN), GEMMA]
        with self.assertRaisesRegex(study_chat.AppError, "room"):
            self.pick("planner", models, ["gemma"], background=True)
        chosen = self.pick("planner", [loaded(INKLING), GEMMA], ["gemma"], background=True)
        self.assertEqual(chosen, {"model": "gemma", "load": True, "unload": []})

    def test_unknown_memory_unloads_the_others_like_today_but_background_waits(self):
        chosen = self.pick("chat", [loaded(GEMMA), CODER, INKLING], ["inkling"], memory=None)
        self.assertEqual(chosen, {"model": "inkling", "load": True, "unload": ["gemma"]})
        with self.assertRaisesRegex(study_chat.AppError, "room"):
            self.pick("planner", [loaded(INKLING), GEMMA], ["gemma"], memory=None, background=True)

    def test_a_model_already_loading_is_waited_for(self):
        chosen = self.pick("chat", [model("inkling", 18, state="loading"), QWEN], ["inkling", "qwen"])
        self.assertEqual(chosen, {"model": "inkling", "load": True, "unload": []})

    def test_clear_messages_when_nothing_can_be_used(self):
        with self.assertRaisesRegex(study_chat.AppError, "Add models to the Chat list"):
            self.pick("chat", [INKLING], [])
        with self.assertRaisesRegex(study_chat.AppError, "Hard questions list fits"):
            self.pick("hard", [BIG], ["big"], memory=32 * GB)
        with self.assertRaisesRegex(study_chat.AppError, "read images"):
            self.pick("chat", [FLINT], ["flint"], vision=True)
        with self.assertRaisesRegex(study_chat.AppError, "Add models"):
            self.pick("chat", [INKLING], ["removed-model"])   # an uninstalled entry is skipped

    def test_nothing_is_loaded_or_changed(self):
        models = [loaded(INKLING), GEMMA]
        before = [dict(entry) for entry in models]
        self.pick("planner", models, ["gemma"])
        self.assertEqual(models, before)


if __name__ == "__main__":
    unittest.main()
