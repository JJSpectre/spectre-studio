"""Search all libraries at once (user, 2026-12-14): an "All libraries" scope that covers every indexed course.

Made-up courses and libraries; nothing touches the real notes, index or saved chats.
"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import chats
import study_chat
from test_workspace_routes import RouteCase

LIBRARIES = [{"id": "math", "name": "Math", "courses": ["MATH-1"]},
             {"id": "science", "name": "Science", "courses": ["BIO-1", "CHEM-1"]}]
INDEXED = ["BIO-1", "CHEM-1", "HIST-1", "MATH-1"]   # HIST-1 is in no library (Unsorted)


class AllLibrariesScope(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.last = Path(temp.name) / "last_course.txt"
        for setting in (patch.object(study_chat, "LIBRARIES", LIBRARIES),
                        patch.object(study_chat, "courses", return_value=list(INDEXED)),
                        patch.object(study_chat, "LAST_COURSE", self.last)):
            setting.start()
            self.addCleanup(setting.stop)

    def test_all_libraries_searches_every_indexed_course(self):
        scope = study_chat.search_scope("library:all")
        self.assertEqual(scope.courses, tuple(INDEXED))
        self.assertEqual(scope.where, {"course": {"$in": INDEXED}})
        self.assertEqual(scope.label, "All libraries")
        self.assertIn("All libraries", scope.heading)

    def test_one_indexed_course_is_searched_directly(self):
        with patch.object(study_chat, "courses", return_value=["MATH-1"]):
            self.assertEqual(study_chat.search_scope("library:all").where, {"course": "MATH-1"})

    def test_nothing_indexed_is_refused(self):
        with patch.object(study_chat, "courses", return_value=[]):
            with self.assertRaises(study_chat.AppError):
                study_chat.search_scope("library:all")

    def test_a_library_or_course_still_narrows_the_search(self):
        self.assertEqual(study_chat.search_scope("library:science").courses, ("BIO-1", "CHEM-1"))
        self.assertEqual(study_chat.search_scope("course:HIST-1").courses, ("HIST-1",))

    def test_all_libraries_is_the_default_until_something_else_is_chosen(self):
        self.assertEqual(study_chat.default_scope(INDEXED), "library:all")
        study_chat.save_last_scope("library:all")
        self.assertEqual(study_chat.default_scope(INDEXED), "library:all")
        study_chat.save_last_scope("course:MATH-1")
        self.assertEqual(study_chat.default_scope(INDEXED), "course:MATH-1")
        study_chat.save_last_scope("library:science")
        self.assertEqual(study_chat.default_scope(INDEXED), "library:science")
        self.assertEqual(study_chat.default_scope([]), "")


class KeywordWarmUp(unittest.TestCase):
    """All libraries is the default, so its first search would build every course's keyword data (about 30 s on
    the user's 85,000 passages). The app builds it in the background when it opens instead."""

    def test_every_course_is_prepared_once(self):
        built = []
        with (patch.object(study_chat, "courses", return_value=list(INDEXED)),
              patch.object(study_chat, "course_keywords", side_effect=built.append)):
            study_chat.warm_keywords()
        self.assertEqual(built, INDEXED)

    def test_it_stops_while_the_index_is_being_changed(self):
        built = []

        def build(course):
            built.append(course)
            study_chat.WORK_FOR["path"] = "/api/rebuild"   # Update index starts after the first course

        self.addCleanup(study_chat.WORK_FOR.update, {"path": ""})
        with (patch.object(study_chat, "courses", return_value=list(INDEXED)),
              patch.object(study_chat, "course_keywords", side_effect=build)):
            study_chat.WORK.acquire()
            try:
                study_chat.warm_keywords()
            finally:
                study_chat.WORK.release()
        self.assertEqual(built, INDEXED[:1])

    def test_a_problem_is_logged_not_raised(self):
        with (patch.object(study_chat, "courses", side_effect=RuntimeError("made-up")),
              patch("traceback.print_exc") as logged):
            study_chat.warm_keywords()
        logged.assert_called_once()

    def test_a_search_and_the_warm_up_build_a_course_only_once(self):
        # Both run course_keywords at once; the lock makes the second one wait and reuse the first one's data.
        index = {"holders": {}, "vocabulary": {}, "words": {}, "positions": {"a": 0}}
        reads = []

        def read(collection, where, include):
            reads.append(where)
            return {"ids": ["a"], "documents": ["made up words"]}

        import threading
        with (patch.object(study_chat, "index_rows", return_value=index),
              patch.object(study_chat, "index_collection"),
              patch.object(study_chat, "read_passages", side_effect=read)):
            threads = [threading.Thread(target=study_chat.course_keywords, args=("BIO-1",)) for _ in range(4)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(reads, [{"course": "BIO-1"}])
        self.assertIsInstance(study_chat.KEYWORDS_LOCK, type(threading.RLock()))


class AllLibrariesRoutes(RouteCase):
    def setUp(self):
        super().setUp()
        profile = patch.dict("os.environ", {"LOCALAPPDATA": str(self.root / "local-app-data")})
        profile.start()
        self.addCleanup(profile.stop)
        for setting in (patch.object(study_chat, "LIBRARIES", LIBRARIES),
                        patch.object(study_chat, "courses", return_value=list(INDEXED))):
            setting.start()
            self.addCleanup(setting.stop)

    def test_a_project_can_use_all_libraries(self):
        project = self.post("/api/project-create", {"name": "Lab"})["value"]["project"]["id"]
        listed = self.post("/api/project-resources", {"id": project})["value"]["libraries"]
        self.assertEqual(listed[0], {"id": "all", "name": "All libraries"})
        saved = self.post("/api/project-resource-set",
                          {"id": project, "kind": "library", "action": "select", "value": "all"})
        self.assertEqual(saved["status"], 200, saved)
        self.assertEqual(saved["value"]["resources"]["library"], "all")

        def search(query, scope, limit):
            self.assertEqual(scope.courses, tuple(INDEXED))
            return [({"source": "HIST-1/notes.md", "course": "HIST-1"}, "A HISTORY NOTE")]

        with patch.object(study_chat, "search_passages", side_effect=search) as retrieve:
            reply = self.post("/api/project-ask", {"id": project, "question": "Anything?", "use_notes": True})
        self.assertEqual(reply["status"], 200, reply)
        retrieve.assert_called_once()
        self.assertIn("A HISTORY NOTE", self.payloads[-1]["messages"][-1]["content"])

    def test_code_can_search_all_libraries_and_saves_its_name(self):
        def search(query, scope, limit, ask=None):
            self.assertEqual(scope.courses, tuple(INDEXED))
            return []

        with patch.object(study_chat, "search_passages", side_effect=search) as retrieve:
            sent = self.post("/api/code-ask", {"question": "What is a loop?", "search_notes": True,
                                               "library_id": "all"})
        self.assertEqual(sent["status"], 200, sent)
        retrieve.assert_called_once()
        saved = chats.load_chat(self.chats, sent["value"]["chat"]["id"])
        self.assertEqual(saved["library"], {"id": "all", "name": "All libraries"})


if __name__ == "__main__":
    unittest.main()
