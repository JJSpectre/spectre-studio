"""The Code page's model picker: /api/code-model and /api/code-model-pick (Code page, C4).

Run from the project folder:  python -m unittest discover -s tests -v
The Code picker loads exactly like Chat's sidebar picker (one shared helper) and then saves the
Code assistant role instead of Chat's session choice. A fake backend with made-up models
(rule 10); engine.json is a temporary file; nothing talks to LM Studio.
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
from test_chat_switch import SwitchCase  # noqa: E402
from test_engine import model  # noqa: E402

BIG = model("maker/big-27b", "Big 27B", vision=True, tools=True)
TOOLED = model("maker/tooled-8b", "Tooled 8B", vision=False, tools=True)
CODER = model("maker/tiny-coder-1.5b", "Tiny Coder 1.5B", vision=False, tools=False)
KEEPER = model("maker/keeper-1b", "Keeper 1B", vision=False, tools=False)


class CodeModelCase(SwitchCase):
    def fake(self, loaded=(), keep=(), roles=None, choice=None, contexts=None):
        self.save(roles, keep)
        fake = ChatFake(models=(BIG, TOOLED, CODER, KEEPER))
        fake.set_states({key: "loaded" for key in loaded})
        for key, context in (contexts or {}).items():
            fake.find(key)["context"] = context
        for patch in (mock.patch.object(study_chat, "BACKEND", fake),
                      mock.patch.object(study_chat, "CHAT_CHOICE", choice)):
            patch.start()
            self.addCleanup(patch.stop)
        return fake

    def info(self):
        sent = self.post("/api/code-model")
        self.assertEqual(sent["status"], 200, sent)
        return sent["value"]

    def pick(self, model_id, unload=()):
        return self.post("/api/code-model-pick", {"model": model_id, "unload": list(unload)})

    def saved_code_role(self):
        return study_chat.load_engine_settings()["roles"]["code"]


class WhichModelTheCodePageShows(CodeModelCase):
    def test_without_a_code_role_it_follows_chats_model(self):
        self.fake(loaded=["maker/big-27b", "maker/tooled-8b"], choice="maker/tooled-8b")
        info = self.info()
        self.assertEqual((info["model"], info["saved"], info["loaded"]), ("maker/tooled-8b", False, True))

    def test_a_saved_code_role_is_shown_as_saved(self):
        self.fake(loaded=["maker/big-27b"], roles={"code": "maker/tiny-coder-1.5b"}, choice="maker/big-27b")
        info = self.info()
        self.assertEqual((info["model"], info["saved"], info["loaded"], info["context"]),
                         ("maker/tiny-coder-1.5b", True, False, None))

    def test_the_loaded_context_length_is_reported_and_unknown_stays_unknown(self):
        self.fake(loaded=["maker/big-27b"], roles={"code": "maker/big-27b"}, contexts={"maker/big-27b": 16384})
        self.assertEqual(self.info()["context"], 16384)
        self.fake(loaded=["maker/tooled-8b"], roles={"code": "maker/tooled-8b"})
        self.assertIsNone(self.info()["context"])

    def test_the_prompt_estimate_covers_the_workspace_prompt_and_tools(self):
        self.fake(loaded=["maker/tooled-8b"], roles={"code": "maker/tooled-8b"})
        floor = study_chat.estimated_model_input_tokens({"messages": [
            {"role": "system", "content": study_chat.WORKSPACE_PROMPT.format(
                evidence="the retrieved notes, the read-only tools, and any attached excerpt")},
            {"role": "user", "content": ""}], "tools": study_chat.AGENT_TOOLS})
        self.assertGreaterEqual(self.info()["prompt_tokens"], floor)

    def test_every_installed_model_is_listed_with_what_it_reports(self):
        self.fake(loaded=["maker/big-27b"])
        info = self.info()
        self.assertEqual(info["backend"], "Fake Runtime")
        self.assertEqual([(item["id"], item["vision"], item["tools"]) for item in info["models"]],
                         [("maker/big-27b", True, True), ("maker/tooled-8b", False, True),
                          ("maker/tiny-coder-1.5b", False, False), ("maker/keeper-1b", False, False)])

    def test_offline_lists_nothing_and_guesses_nothing(self):
        fake = self.fake()
        fake.online = False
        info = self.info()
        self.assertEqual((info["online"], info["model"], info["models"]), (False, None, []))

    def test_it_reads_while_an_answer_is_running(self):
        self.fake(loaded=["maker/big-27b"])
        self.assertTrue(study_chat.WORK.acquire(blocking=False))
        try:
            self.assertEqual(self.post("/api/code-model")["status"], 200)
        finally:
            study_chat.WORK.release()


class PickingTheCodeModel(CodeModelCase):
    def test_a_loaded_model_is_saved_at_once_and_nothing_is_loaded(self):
        fake = self.fake(loaded=["maker/big-27b", "maker/tooled-8b"], choice="maker/big-27b")
        sent = self.pick("maker/tooled-8b")
        self.assertEqual(sent["status"], 200, sent)
        self.assertEqual((sent["value"]["model"], sent["value"]["saved"], sent["value"]["name"]),
                         ("maker/tooled-8b", True, "Tooled 8B"))
        self.assertEqual(self.saved_code_role(), "maker/tooled-8b")
        self.assertEqual(study_chat.CHAT_CHOICE, "maker/big-27b", "Chat's picker was changed")
        self.assertEqual(fake.changes(), [])

    def test_an_unloaded_model_comes_back_as_a_plan_and_nothing_is_saved(self):
        fake = self.fake(loaded=["maker/big-27b", "maker/keeper-1b"], keep=["maker/keeper-1b"])
        sent = self.pick("maker/tooled-8b")
        plan = sent["value"]["confirm"]
        self.assertEqual([(item["id"], item["checked"]) for item in plan["unload"]],
                         [("maker/big-27b", True), ("maker/keeper-1b", False)])
        self.assertIsNone(self.saved_code_role())
        self.assertEqual(fake.changes(), [])

    def test_a_confirmed_pick_unloads_only_what_was_shown_then_saves_the_role(self):
        fake = self.fake(loaded=["maker/big-27b", "maker/keeper-1b"], keep=["maker/keeper-1b"])
        sent = self.pick("maker/tooled-8b", ["maker/big-27b"])
        self.assertEqual(sent["status"], 200, sent)
        self.assertEqual(fake.changes(), [("eject", "maker/big-27b"), ("load", "maker/tooled-8b")])
        self.assertEqual(fake.find("maker/keeper-1b")["state"], "loaded")
        self.assertEqual((self.saved_code_role(), sent["value"]["model"]), ("maker/tooled-8b", "maker/tooled-8b"))

    def test_a_changed_unload_list_asks_again_and_changes_nothing(self):
        fake = self.fake(loaded=["maker/big-27b", "maker/tiny-coder-1.5b"])   # the coder loaded after the plan
        sent = self.pick("maker/tooled-8b", ["maker/big-27b"])
        self.assertEqual([item["id"] for item in sent["value"]["confirm"]["unload"]],
                         ["maker/big-27b", "maker/tiny-coder-1.5b"])
        self.assertEqual((fake.changes(), self.saved_code_role()), ([], None))

    def test_a_failed_load_after_an_eject_keeps_the_saved_role(self):
        fake = self.fake(loaded=["maker/big-27b"], roles={"code": "maker/tiny-coder-1.5b"})
        fake.load_error = BackendError("Fake Runtime ran out of memory.")
        sent = self.pick("maker/tooled-8b", ["maker/big-27b"])
        self.assertEqual(sent["status"], 400)
        message = sent["value"]["error"]
        self.assertIn("Tooled 8B didn't load. Fake Runtime ran out of memory.", message)
        self.assertIn("Big 27B was unloaded first.", message)
        self.assertTrue(message.endswith("Your Code assistant stays as it was."), message)
        self.assertEqual(self.saved_code_role(), "maker/tiny-coder-1.5b")
        again = self.pick("maker/tooled-8b", ["maker/big-27b"])   # the same confirmation, sent again
        self.assertEqual(again["value"]["confirm"]["unload"], [])
        self.assertEqual(fake.changes(), [("eject", "maker/big-27b"), ("load", "maker/tooled-8b")])

    def test_a_pick_without_an_unload_list_or_for_an_uninstalled_model_is_refused(self):
        fake = self.fake(loaded=["maker/big-27b"])
        self.assertEqual(self.post("/api/code-model-pick", {"model": "maker/tooled-8b"})["value"]["error"],
                         "Choose which models to unload first.")
        self.assertEqual(self.pick("maker/removed-3b")["status"], 400)
        self.assertEqual((fake.changes(), self.saved_code_role()), ([], None))

    def test_chats_picker_never_changes_the_code_role(self):
        self.fake(loaded=["maker/big-27b", "maker/tooled-8b"], roles={"code": "maker/tiny-coder-1.5b"})
        sent = self.post("/api/model", {"model": "maker/tooled-8b", "unload": []})
        self.assertEqual(sent["status"], 200, sent)
        self.assertEqual((study_chat.CHAT_CHOICE, self.saved_code_role()), ("maker/tooled-8b", "maker/tiny-coder-1.5b"))


if __name__ == "__main__":
    unittest.main()
