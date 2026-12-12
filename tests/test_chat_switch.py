"""Chat answers with the Engine roles, and the sidebar switch asks first (Engine phase 1, E3c).

Run from the project folder:  python -m unittest discover -s tests -v
A fake backend with made-up models (rule 10) and a fake model that streams canned replies.
Nothing here talks to LM Studio, and nothing is loaded or ejected except in the fake.
"""

import io
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.error import URLError

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import study_chat  # noqa: E402
from model_backends import BackendError  # noqa: E402
from test_chat_models import ChatFake  # noqa: E402
from test_engine import EngineCase, model  # noqa: E402

ALPHA = model("maker/alpha-27b", "Alpha 27B", vision=True, tools=True)
BETA = model("maker/beta-3b", "Beta 3B", vision=False, tools=False)
SEEING = model("maker/seeing-9b", "Seeing 9B", vision=True, tools=None)
CODER = model("maker/tiny-coder-1.5b", "Tiny Coder 1.5B", vision=None, tools=None)   # keep loaded
IMAGE = "data:image/png;base64,iVBORw0KGgo="


class FakeModel:
    """Stands in for stream_completion. Records each request; replies from a script."""

    def __init__(self, replies=None):
        self.payloads, self.replies = [], list(replies or [])

    def __call__(self, payload, started, tokens, stats=None):   # stats: run details (redesign D2)
        self.payloads.append(json.loads(json.dumps(payload)))
        if self.replies:
            return self.replies.pop(0)
        return "The answer [1].", "", [], "stop", tokens + 5


class SwitchCase(EngineCase):
    def setUp(self):
        super().setUp()

        def refuse(request, timeout=None):
            raise URLError(ConnectionRefusedError("no request leaves these tests"))
        for patch in (mock.patch.object(study_chat, "urlopen", refuse),
                      mock.patch.object(study_chat, "ensure_lm", lambda: None),
                      mock.patch.object(study_chat, "CHAT_CHOICE", None),
                      mock.patch.object(study_chat, "course_info", lambda: {"courses": []})):
            patch.start()
            self.addCleanup(patch.stop)

    def fake(self, loaded=(), keep=(), roles=None):
        self.save(roles, keep)
        fake = ChatFake(models=(ALPHA, BETA, SEEING, CODER))
        fake.set_states({key: "loaded" for key in loaded})
        patch = mock.patch.object(study_chat, "BACKEND", fake)
        patch.start()
        self.addCleanup(patch.stop)
        return fake

    def post(self, path, value=None):
        body = json.dumps(value or {}).encode("utf-8")
        handler = study_chat.Handler.__new__(study_chat.Handler)
        handler.path = path
        handler.headers = {"Host": f"{study_chat.HOST}:{study_chat.PORT}", "Origin": study_chat.ORIGIN,
                           "X-Study-Token": study_chat.TOKEN, "Content-Length": str(len(body))}
        handler.rfile = io.BytesIO(body)
        sent = {}
        handler.reply = lambda status, reply, as_html=False: sent.update(status=status, value=reply)
        handler.do_POST()
        return sent


class AnswerCase(SwitchCase):
    """answer_question with retrieval faked: one passage, one scope."""

    def setUp(self):
        super().setUp()
        self.model = FakeModel()
        self.prepared = []
        self.phrases = []

        def prepare(data, query=None, chosen=None, solve_tools=True):
            self.prepared.append(query)
            scope = SimpleNamespace(label="Made-up course", files=[])
            return scope, [{"source": "made-up.txt", "text": "A passage."}], [
                {"role": "system", "content": "Answer from the passages."},
                {"role": "user", "content": data.get("question") or query}]

        def image_query(instance, image):
            self.phrases.append(instance)
            return "a phrase from the image"

        for patch in (mock.patch.object(study_chat, "prepare_question", prepare),
                      mock.patch.object(study_chat, "stream_completion", self.model),
                      mock.patch.object(study_chat, "image_query", image_query),
                      mock.patch.object(study_chat, "question_image", lambda value: value)):
            patch.start()
            self.addCleanup(patch.stop)

    def ask(self, **data):
        return study_chat.answer_question({"mode": "explain", "question": "What is it?", **data})


class AnswersUseOneResolvedModel(AnswerCase):
    def test_explain_uses_the_loaded_chat_model_and_loads_nothing(self):
        fake = self.fake(loaded=["maker/alpha-27b"])
        result = self.ask()
        self.assertEqual(result["model"], "Alpha 27B")
        self.assertEqual([payload["model"] for payload in self.model.payloads], ["maker/alpha-27b:1"])
        self.assertEqual(fake.changes(), [])

    def test_the_session_choice_answers(self):
        self.fake(loaded=["maker/alpha-27b", "maker/beta-3b"], roles={"chat": "maker/alpha-27b"})
        with mock.patch.object(study_chat, "CHAT_CHOICE", "maker/beta-3b"):
            self.assertEqual(self.ask()["model"], "Beta 3B")

    def test_a_model_that_isnt_loaded_stops_before_any_search(self):
        fake = self.fake(loaded=["maker/alpha-27b"], roles={"chat": "maker/beta-3b"})
        with self.assertRaises(study_chat.AppError) as caught:
            self.ask()
        self.assertIn("Beta 3B isn't loaded", str(caught.exception))
        self.assertEqual((self.prepared, self.model.payloads, fake.changes()), ([], [], []))

    def test_the_page_is_told_which_model_to_offer_to_load(self):
        # E5: Chat keeps the question and offers Load... for the model named in the reply.
        fake = self.fake(loaded=["maker/alpha-27b"], roles={"chat": "maker/beta-3b"})
        with mock.patch.object(study_chat, "save_chat_turn", lambda *args, **kwargs: None):
            sent = self.post("/api/ask", {"mode": "explain", "question": "What is it?"})
        self.assertEqual(sent["status"], 400)
        self.assertEqual(sent["value"]["load"], "maker/beta-3b")
        self.assertIn("Beta 3B isn't loaded. Your question is kept.", sent["value"]["error"])
        self.assertNotIn("sidebar", sent["value"]["error"])
        self.assertEqual((self.model.payloads, fake.changes()), ([], []))

    def test_other_stops_name_no_model_to_load(self):
        self.fake(loaded=["maker/alpha-27b", "maker/beta-3b"])   # several loaded, no default
        sent = self.post("/api/ask", {"mode": "explain", "question": "What is it?"})
        self.assertEqual(sent["status"], 400)
        self.assertNotIn("load", sent["value"])

    def test_image_phrase_and_answer_use_the_same_copy(self):
        self.fake(loaded=["maker/alpha-27b"])
        result = self.ask(question="", image=IMAGE)
        self.assertEqual(self.phrases, ["maker/alpha-27b:1"])
        self.assertEqual([payload["model"] for payload in self.model.payloads], ["maker/alpha-27b:1"])
        self.assertEqual(result["searched"]["query"], "a phrase from the image")

    def test_without_vision_the_image_role_answers_the_whole_question(self):
        fake = self.fake(loaded=["maker/beta-3b", "maker/seeing-9b"],
                         roles={"chat": "maker/beta-3b", "image": "maker/seeing-9b"})
        result = self.ask(question="", image=IMAGE)
        self.assertEqual(self.phrases, ["maker/seeing-9b:1"])
        self.assertEqual([payload["model"] for payload in self.model.payloads], ["maker/seeing-9b:1"])
        self.assertEqual(result["model"], "Seeing 9B")
        self.assertEqual(fake.changes(), [])

    def test_no_vision_model_stops_with_a_suggestion(self):
        self.fake(loaded=["maker/beta-3b"])
        with self.assertRaises(study_chat.AppError) as caught:
            self.ask(question="What does this show?", image=IMAGE)
        self.assertIn("Beta 3B can't read images", str(caught.exception))
        self.assertNotIn("Qwen", str(caught.exception))
        self.assertEqual(self.model.payloads, [])

    def test_every_solve_tool_round_uses_the_same_copy(self):
        self.fake(loaded=["maker/alpha-27b"])
        self.model.replies = [
            ("", "", [{"id": "c1", "name": "calculate", "arguments": json.dumps({"expression": "2+2"})}],
             "tool_calls", 3),
            ("It is 4 [1].", "", [], "stop", 6)]
        result = self.ask(mode="solve", question="What is 2+2?")
        self.assertEqual(len(self.model.payloads), 2)
        self.assertEqual({payload["model"] for payload in self.model.payloads}, {"maker/alpha-27b:1"})
        self.assertIn("4", result["answer"])


class SidebarSwitch(SwitchCase):
    def test_picking_a_loaded_model_changes_nothing_else(self):
        fake = self.fake(loaded=["maker/alpha-27b", "maker/beta-3b"])
        sent = self.post("/api/model", {"model": "maker/beta-3b", "unload": []})
        self.assertEqual(sent["status"], 200)
        self.assertEqual((sent["value"]["model"], sent["value"]["name"]), ("maker/beta-3b", "Beta 3B"))
        self.assertEqual(study_chat.CHAT_CHOICE, "maker/beta-3b")
        self.assertEqual(fake.changes(), [])

    def test_an_unloaded_model_comes_back_as_a_plan_to_confirm(self):
        fake = self.fake(loaded=["maker/alpha-27b", "maker/tiny-coder-1.5b"], keep=["maker/tiny-coder-1.5b"])
        sent = self.post("/api/model", {"model": "maker/seeing-9b", "unload": []})
        self.assertEqual(sent["status"], 200)
        plan = sent["value"]["confirm"]
        self.assertEqual(plan["model"]["name"], "Seeing 9B")
        self.assertEqual([(item["id"], item["checked"]) for item in plan["unload"]],
                         [("maker/alpha-27b", True), ("maker/tiny-coder-1.5b", False)])
        self.assertIsNone(study_chat.CHAT_CHOICE)
        self.assertEqual(fake.changes(), [])

    def test_a_confirmed_switch_unloads_only_what_was_shown(self):
        fake = self.fake(loaded=["maker/alpha-27b", "maker/tiny-coder-1.5b"], keep=["maker/tiny-coder-1.5b"])
        sent = self.post("/api/model", {"model": "maker/seeing-9b", "unload": ["maker/alpha-27b"]})
        self.assertEqual(sent["status"], 200, sent)
        self.assertEqual(fake.changes(), [("eject", "maker/alpha-27b"), ("load", "maker/seeing-9b")])
        self.assertEqual((sent["value"]["model"], study_chat.CHAT_CHOICE), ("maker/seeing-9b", "maker/seeing-9b"))
        self.assertEqual(fake.find("maker/tiny-coder-1.5b")["state"], "loaded")

    def test_a_changed_unload_list_asks_again_and_changes_nothing(self):
        fake = self.fake(loaded=["maker/alpha-27b", "maker/beta-3b"])   # Beta loaded after the plan was shown
        sent = self.post("/api/model", {"model": "maker/seeing-9b", "unload": ["maker/alpha-27b"]})
        self.assertEqual([item["id"] for item in sent["value"]["confirm"]["unload"]],
                         ["maker/alpha-27b", "maker/beta-3b"])
        self.assertEqual(fake.changes(), [])
        self.assertIsNone(study_chat.CHAT_CHOICE)

    def test_a_shorter_unload_list_also_asks_again(self):
        fake = self.fake(loaded=["maker/alpha-27b"])   # Beta was unloaded after the plan was shown
        sent = self.post("/api/model", {"model": "maker/seeing-9b",
                                        "unload": ["maker/alpha-27b", "maker/beta-3b"]})
        self.assertIn("confirm", sent["value"])
        self.assertEqual(fake.changes(), [])

    # E5: the Load dialog has checkboxes. The page sends the models it showed ("shown") and the
    # checked ones ("unload"). Any checked subset is allowed; a list that's out of date asks again.
    def test_the_user_can_keep_a_checked_model_loaded(self):
        fake = self.fake(loaded=["maker/alpha-27b", "maker/tiny-coder-1.5b"], keep=["maker/tiny-coder-1.5b"])
        sent = self.post("/api/model", {"model": "maker/seeing-9b", "unload": [],
                                        "shown": ["maker/alpha-27b", "maker/tiny-coder-1.5b"]})
        self.assertEqual(sent["status"], 200, sent)
        self.assertEqual(fake.changes(), [("load", "maker/seeing-9b")])
        self.assertEqual(study_chat.CHAT_CHOICE, "maker/seeing-9b")

    def test_the_user_can_unload_a_keep_loaded_model(self):
        fake = self.fake(loaded=["maker/alpha-27b", "maker/tiny-coder-1.5b"], keep=["maker/tiny-coder-1.5b"])
        sent = self.post("/api/model", {"model": "maker/seeing-9b", "unload": ["maker/tiny-coder-1.5b"],
                                        "shown": ["maker/tiny-coder-1.5b", "maker/alpha-27b"]})
        self.assertEqual(sent["status"], 200, sent)
        self.assertEqual(fake.changes(), [("eject", "maker/tiny-coder-1.5b"), ("load", "maker/seeing-9b")])

    def test_an_out_of_date_list_asks_again_with_checkboxes_too(self):
        fake = self.fake(loaded=["maker/alpha-27b", "maker/beta-3b"])   # Beta loaded after the dialog opened
        sent = self.post("/api/model", {"model": "maker/seeing-9b", "unload": [], "shown": ["maker/alpha-27b"]})
        self.assertEqual([item["id"] for item in sent["value"]["confirm"]["unload"]], ["maker/alpha-27b", "maker/beta-3b"])
        self.assertEqual((fake.changes(), study_chat.CHAT_CHOICE), ([], None))

    def test_only_shown_models_can_be_unloaded(self):
        fake = self.fake(loaded=["maker/alpha-27b"])
        for body in ({"unload": ["maker/beta-3b"], "shown": ["maker/alpha-27b"]},
                     {"unload": [], "shown": "maker/alpha-27b"}):
            with self.subTest(body=body):
                sent = self.post("/api/model", {"model": "maker/seeing-9b", **body})
                self.assertEqual(sent["status"], 400)
                self.assertEqual(sent["value"]["error"], "Choose which models to unload first.")
        self.assertEqual(fake.changes(), [])

    def test_a_failed_load_after_an_eject_keeps_the_previous_choice(self):
        fake = self.fake(loaded=["maker/alpha-27b"])
        self.post("/api/model", {"model": "maker/alpha-27b", "unload": []})
        fake.load_error = BackendError("Fake Runtime ran out of memory.")
        sent = self.post("/api/model", {"model": "maker/seeing-9b", "unload": ["maker/alpha-27b"]})
        self.assertEqual(sent["status"], 400)
        message = sent["value"]["error"]
        self.assertIn("Seeing 9B didn't load", message)
        self.assertIn("Fake Runtime ran out of memory.", message)
        self.assertIn("Alpha 27B was unloaded", message)
        self.assertNotIn("LM Studio", message)
        self.assertEqual(study_chat.CHAT_CHOICE, "maker/alpha-27b")
        # The status now shows the previous model as it really is: no longer loaded.
        listed = self.post("/api/chat-models")["value"]
        self.assertEqual((listed["model"], listed["loaded"]), ("maker/alpha-27b", False))
        # Sending the same confirmation again reloads nothing: the plan changed, so it asks again.
        again = self.post("/api/model", {"model": "maker/seeing-9b", "unload": ["maker/alpha-27b"]})
        self.assertEqual(again["value"]["confirm"]["unload"], [])
        self.assertEqual(fake.changes(), [("eject", "maker/alpha-27b"), ("load", "maker/seeing-9b")])

    def test_a_switch_without_an_unload_list_is_refused(self):
        fake = self.fake(loaded=["maker/alpha-27b"])
        sent = self.post("/api/model", {"model": "maker/beta-3b"})
        self.assertEqual(sent["status"], 400)
        self.assertEqual(sent["value"]["error"], "Choose which models to unload first.")
        self.assertIsNone(study_chat.CHAT_CHOICE)
        self.assertEqual(fake.changes(), [])


class PickerList(SwitchCase):
    def test_every_installed_model_is_listed_with_what_it_reports(self):
        self.fake(loaded=["maker/alpha-27b", "maker/tiny-coder-1.5b"], keep=["maker/tiny-coder-1.5b"])
        listed = self.post("/api/chat-models")["value"]
        self.assertEqual(listed["backend"], "Fake Runtime")
        self.assertEqual((listed["model"], listed["loaded"]), ("maker/alpha-27b", True))
        by_id = {item["id"]: item for item in listed["models"]}
        self.assertEqual(list(by_id), ["maker/alpha-27b", "maker/beta-3b", "maker/seeing-9b",
                                       "maker/tiny-coder-1.5b"])   # no name filter
        self.assertEqual((by_id["maker/beta-3b"]["vision"], by_id["maker/beta-3b"]["tools"]), (False, False))
        self.assertEqual((by_id["maker/seeing-9b"]["vision"], by_id["maker/seeing-9b"]["tools"]), (True, None))

    def test_the_list_has_what_the_model_field_and_sidebar_card_show(self):
        # E5: Chat's Model field labels and the sidebar's per-feature card come from this one list.
        self.fake(loaded=["maker/alpha-27b", "maker/beta-3b", "maker/tiny-coder-1.5b"], keep=["maker/tiny-coder-1.5b"],
                  roles={"chat": "maker/alpha-27b", "code": "maker/seeing-9b"})
        with mock.patch.object(study_chat, "CHAT_CHOICE", "maker/beta-3b"):
            listed = self.post("/api/chat-models")["value"]
        self.assertEqual((listed["model"], listed["default"], listed["session"]), ("maker/beta-3b", "maker/alpha-27b", True))
        self.assertEqual(listed["code"], {"model": "maker/seeing-9b", "saved": True})
        by_id = {item["id"]: item for item in listed["models"]}
        self.assertEqual({key: by_id["maker/tiny-coder-1.5b"][key] for key in ("state", "keep_loaded", "size", "params")},
                         {"state": "loaded", "keep_loaded": True, "size": 1_000_000_000, "params": None})
        self.assertEqual(by_id["maker/seeing-9b"]["state"], "not-loaded")

    def test_the_list_has_what_chats_status_strip_shows(self):
        # Redesign D2: the strip shows the build and context as the backend reports them (None when it doesn't).
        self.fake(loaded=["maker/alpha-27b"], roles={"chat": "maker/alpha-27b"})
        model = self.post("/api/chat-models")["value"]["models"][0]
        self.assertTrue({"quantization", "context", "max_context"} <= set(model))
        self.assertEqual(self.post("/api/chat-models")["value"]["embedder"],
                         {"model": study_chat.EMBED_MODEL, "device": study_chat.EMBED_DEVICE})

    def test_without_a_session_pick_or_code_default_code_follows_chat(self):
        self.fake(loaded=["maker/alpha-27b"], roles={"chat": "maker/alpha-27b"})
        listed = self.post("/api/chat-models")["value"]
        self.assertEqual((listed["model"], listed["default"], listed["session"]), ("maker/alpha-27b", "maker/alpha-27b", False))
        self.assertEqual(listed["code"], {"model": "maker/alpha-27b", "saved": False})
        with mock.patch.object(study_chat, "CHAT_CHOICE", "maker/alpha-27b"):   # picking the default itself
            listed = self.post("/api/chat-models")["value"]
        self.assertEqual((listed["model"], listed["session"]), ("maker/alpha-27b", False))

    def test_nothing_reads_lm_studio_directly_any_more(self):
        # E5 closes the HANDOFF item: the sidebar's live state comes from the backend layer.
        self.assertFalse(hasattr(study_chat, "model_state"))
        self.assertFalse(hasattr(study_chat, "lm_json"))
        self.fake(loaded=["maker/alpha-27b"])
        self.assertEqual(self.post("/api/model-state", {"model": "maker/alpha-27b"})["status"], 404)

    def test_the_list_is_read_while_other_work_runs(self):
        self.fake(loaded=["maker/alpha-27b"])
        self.assertTrue(study_chat.WORK.acquire(blocking=False))
        try:
            sent = self.post("/api/chat-models")
        finally:
            study_chat.WORK.release()
        self.assertEqual((sent["status"], sent["value"]["model"]), (200, "maker/alpha-27b"))

    def test_offline_lists_nothing_and_guesses_nothing(self):
        fake = self.fake()
        fake.online = False
        listed = self.post("/api/chat-models")["value"]
        self.assertEqual((listed["online"], listed["model"], listed["models"]), (False, None, []))

    def test_status_uses_the_same_list(self):
        self.fake(loaded=["maker/beta-3b"])
        with mock.patch.object(study_chat, "lm_online", lambda: True):
            status = self.post("/api/status")["value"]
        self.assertEqual((status["model"], status["loaded"], len(status["models"])), ("maker/beta-3b", True, 4))
        self.assertNotIn("pending_load", status)


if __name__ == "__main__":
    unittest.main()
