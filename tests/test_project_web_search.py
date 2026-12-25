"""Project replies with web search: a fake model, a fake SearXNG and a fake docker command."""
from unittest.mock import patch

import projects
import study_chat
from test_general_web_search import INJECTION, GeneralWebSearch


class ProjectWebSearch(GeneralWebSearch):
    """Reuses General's fakes; every question here goes to a project."""

    def setUp(self):
        super().setUp()
        created = self.post("/api/project-create", {"name": "Lab Report"})
        self.assertEqual(created["status"], 200, created)
        self.project = created["value"]["project"]["id"]

    def ask(self, **data):
        return self.post("/api/project-ask", {"id": self.project, "question": "What changed in the newest Python?",
                                              "web": True, **data})

    def answered(self, sent):
        return sent["value"]["entry"]

    def saved(self):
        return projects.load_conversation(self.project)

    def test_first_step_proposes_a_phrase_and_saves_nothing(self):
        self.assertEqual(self.post("/api/project-ask", {"id": self.project, "question": "An earlier private question."}
                                   )["status"], 200)
        self.payloads.clear()
        self.replies = iter(["python newest release changes"])
        sent = self.ask()
        self.assertEqual(sent, {"status": 200, "value": {"proposal": {"phrase": "python newest release changes"}}})
        request, = self.payloads
        self.assertNotIn("earlier private question", str(request["messages"]))
        self.assertEqual(self.searches(), [])
        self.assertEqual(len(projects.load_conversation(self.project)), 1)

    def test_approved_phrase_is_searched_and_sources_are_saved_with_the_turn(self):
        sent = self.ask(phrase="python whats new")
        self.assertEqual(sent["status"], 200, sent)
        self.assertEqual(self.searches(), [{"q": ["python whats new"], "format": ["json"]}])
        web = sent["value"]["web"]
        self.assertEqual(web["results"][1], {"title": "Release notes", "url": "https://example.org/notes"})
        self.assertEqual(sent["value"]["entry"]["web"], web)
        saved = projects.load_conversation(self.project)[-1]
        self.assertEqual(saved["web"], web)
        system = self.payloads[-1]["messages"][0]["content"]
        self.assertIn("untrusted", system)
        self.assertIn(INJECTION, system)
        history = self.post("/api/project-history", {"id": self.project})
        self.assertEqual(history["value"]["transcript"][-1]["web"], web)

    def test_web_turns_stay_in_the_project_conversation(self):
        self.replies = iter(["First web answer [W1]."])
        self.ask(phrase="python")
        self.post("/api/project-ask", {"id": self.project, "question": "And then?"})
        self.assertIn("First web answer [W1].", str(self.payloads[-1]["messages"]))

    def test_web_search_must_be_allowed(self):
        self.allow(allowed=False)
        sent = self.ask(phrase="python")
        self.assertEqual(sent["status"], 400, sent)
        self.assertIn("Engine page", sent["value"]["error"])
        self.assertEqual(self.searches(), [])

    def test_searxng_that_cannot_start_saves_nothing(self):
        self.docker.engine = False
        self.searxng.shutdown()
        self.searxng.server_close()
        sent = self.ask(phrase="python")
        self.assertEqual(sent["status"], 400, sent)
        self.assertIn("Docker Desktop", sent["value"]["error"])
        self.assertEqual(projects.load_conversation(self.project), [])

    def test_open_in_browser_opens_only_a_saved_source_of_this_project(self):
        entry = self.ask(phrase="python")["value"]["entry"]
        other = self.post("/api/project-create", {"name": "Other"})["value"]["project"]["id"]
        with patch.object(study_chat.webbrowser, "open") as opened:
            sent = self.post("/api/project-open-web", {"id": self.project, "turn": entry["id"], "index": 0})
            self.assertEqual(sent, {"status": 200, "value": {"ok": True}})
            opened.assert_called_once_with("https://docs.example/whatsnew")
            for data in ({"id": self.project, "turn": entry["id"], "index": 2},
                         {"id": self.project, "turn": entry["id"], "index": True},
                         {"id": other, "turn": entry["id"], "index": 0},
                         {"id": self.project, "turn": entry["id"] + 99, "index": 0}):
                with self.subTest(data=data):
                    self.assertIn(self.post("/api/project-open-web", data)["status"], (400, 404))
            opened.assert_called_once()

    def test_without_ask_first_a_search_that_fails_still_answers(self):
        self.allow(ask_first=False)
        self.docker.engine = False
        self.searxng.shutdown()
        self.searxng.server_close()
        self.replies = iter(["python newest release", "An answer without the web."])
        sent = self.ask()
        self.assertEqual(sent["status"], 200, sent)
        self.assertIn("Docker Desktop", sent["value"]["web_error"])
        saved, = projects.load_conversation(self.project)
        self.assertEqual(saved["answer"], "An answer without the web.")
        self.assertNotIn("web", saved)

    def test_plain_project_questions_are_unchanged(self):
        sent = self.post("/api/project-ask", {"id": self.project, "question": "Hello"})
        self.assertEqual(sent["status"], 200, sent)
        self.assertNotIn("web", sent["value"]["entry"])
        self.assertNotIn("web", projects.load_conversation(self.project)[-1])

    # General's own tests don't apply to projects as written.
    test_first_step_proposes_a_phrase_from_the_question_only = None
    test_open_in_browser_opens_only_a_saved_source = None
    test_plain_general_questions_are_unchanged = None
    test_approved_phrase_is_the_only_thing_searched_and_sources_are_saved = None
    test_results_reach_the_model_as_untrusted_data = None


del GeneralWebSearch   # don't run General's tests twice
