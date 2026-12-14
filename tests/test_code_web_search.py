"""Code answers with web search: a fake model, a fake SearXNG and a fake docker command."""
import json
from unittest.mock import patch

import study_chat
from test_general_web_search import INJECTION, GeneralWebSearch


class CodeWebSearch(GeneralWebSearch):
    """Reuses General's fakes; every question here goes to the Code page."""

    def ask(self, **data):
        return self.post("/api/code-ask", {"question": "What changed in the newest Python?", "web": True, **data})

    def saved(self):
        return [json.loads(path.read_text(encoding="utf-8")) for path in sorted(self.chats.glob("*.json"))]

    def test_first_step_proposes_a_phrase_and_saves_nothing(self):
        self.replies = iter(["python newest release changes"])
        sent = self.ask()
        self.assertEqual(sent, {"status": 200, "value": {"proposal": {"phrase": "python newest release changes"}}})
        request, = self.payloads
        self.assertNotIn("tools", request)
        self.assertEqual(self.searches(), [])
        self.assertEqual(self.saved(), [])

    def test_approved_phrase_is_searched_and_sources_are_saved_with_the_chat(self):
        sent = self.ask(phrase="python whats new")
        self.assertEqual(sent["status"], 200, sent)
        self.assertEqual(self.searches(), [{"q": ["python whats new"], "format": ["json"]}])
        web = sent["value"]["web"]
        self.assertEqual(web["results"][0], {"title": "What's New", "url": "https://docs.example/whatsnew"})
        [chat] = self.saved()
        self.assertEqual(chat["turns"][-1]["web"], web)
        system = self.payloads[-1]["messages"][0]["content"]
        self.assertTrue(system.startswith(study_chat.CODE_PROMPT))
        self.assertIn("untrusted", system)
        self.assertIn(INJECTION, system)

    def test_with_a_folder_and_tools_the_results_reach_the_tool_prompt(self):
        workspace = self.pick(self.folder_a)
        self.replies = iter(["python whats new"])
        proposal = self.ask(workspace_id=workspace, use_tools=True)
        self.assertEqual(proposal["value"], {"proposal": {"phrase": "python whats new"}})
        self.assertNotIn("tools", self.payloads[-1])
        sent = self.ask(workspace_id=workspace, use_tools=True, phrase="python whats new")
        self.assertEqual(sent["status"], 200, sent)
        self.assertEqual(self.payloads[-1]["tools"], study_chat.AGENT_TOOLS)
        system = self.payloads[-1]["messages"][0]["content"]
        self.assertIn("untrusted", system)
        self.assertIn(INJECTION, system)
        self.assertEqual(sent["value"]["web"]["phrase"], "python whats new")

    def test_open_in_browser_opens_only_a_saved_source_of_that_chat(self):
        first = self.post("/api/code-ask", {"question": "Hello"})["value"]["chat"]
        sent = self.ask(phrase="python", chat=first["id"])
        chat = sent["value"]["chat"]
        self.assertEqual(chat["questions"], 2)
        with patch.object(study_chat.webbrowser, "open") as opened:
            done = self.post("/api/code-open-web", {"chat": chat["id"], "turn": 1, "index": 1})
            self.assertEqual(done, {"status": 200, "value": {"ok": True}})
            opened.assert_called_once_with("https://example.org/notes")
            for data in ({"chat": chat["id"], "turn": 0, "index": 0}, {"chat": chat["id"], "turn": 1, "index": 2},
                         {"chat": chat["id"], "turn": True, "index": 0}, {"chat": chat["id"], "turn": -1, "index": 0},
                         {"chat": "nope", "turn": 1, "index": 0}):
                with self.subTest(data=data):
                    self.assertIn(self.post("/api/code-open-web", data)["status"], (400, 404))
            opened.assert_called_once()

    def test_searxng_that_cannot_start_saves_nothing(self):
        self.docker.engine = False
        self.searxng.shutdown()
        self.searxng.server_close()
        sent = self.ask(phrase="python")
        self.assertEqual(sent["status"], 400, sent)
        self.assertIn("Docker Desktop", sent["value"]["error"])
        self.assertEqual(self.payloads, [])
        self.assertEqual(self.saved(), [])

    def test_without_ask_first_both_steps_run_in_one_request(self):
        self.allow(ask_first=False)
        self.replies = iter(["python newest release", "Answer [W1]."])
        sent = self.ask()
        self.assertEqual(sent["status"], 200, sent)
        self.assertEqual(self.searches(), [{"q": ["python newest release"], "format": ["json"]}])
        self.assertEqual(sent["value"]["answer"], "Answer [W1].")

    def test_the_model_can_decide_no_search_is_needed(self):
        self.allow(ask_first=False)
        self.replies = iter(["NONE", "Two plus two is four."])
        sent = self.ask()
        self.assertEqual(sent["status"], 200, sent)
        self.assertEqual(sent["value"]["answer"], "Two plus two is four.")
        self.assertNotIn("web", sent["value"])
        self.assertEqual(self.searches(), [])

    def test_without_ask_first_a_search_that_fails_still_answers(self):
        self.allow(ask_first=False)
        self.docker.engine = False
        self.searxng.shutdown()
        self.searxng.server_close()
        self.replies = iter(["python newest release", "An answer without the web."])
        sent = self.ask()
        self.assertEqual(sent["status"], 200, sent)
        self.assertEqual(sent["value"]["answer"], "An answer without the web.")
        self.assertNotIn("web", sent["value"])
        self.assertIn("Docker Desktop", sent["value"]["web_error"])
        self.assertNotIn("web", self.saved()[0]["turns"][0])

    def test_plain_code_questions_are_unchanged(self):
        sent = self.post("/api/code-ask", {"question": "Hello"})
        self.assertEqual(sent["status"], 200, sent)
        self.assertNotIn("web", sent["value"])
        self.assertNotIn("web", self.saved()[0]["turns"][0])
        self.assertEqual(self.searches(), [])

    # General's own tests that don't apply to Code as written.
    test_first_step_proposes_a_phrase_from_the_question_only = None
    test_open_in_browser_opens_only_a_saved_source = None
    test_plain_general_questions_are_unchanged = None
    test_approved_phrase_is_the_only_thing_searched_and_sources_are_saved = None
    test_results_reach_the_model_as_untrusted_data = None


del GeneralWebSearch   # don't run General's tests twice
