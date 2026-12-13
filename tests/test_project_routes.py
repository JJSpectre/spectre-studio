from unittest.mock import patch

from test_workspace_routes import RouteCase


class ProjectRouteTests(RouteCase):
    def setUp(self):
        super().setUp()
        self.profile = self.root / "local-app-data"
        self.other_profile = self.root / "other-local-app-data"
        profile = patch.dict("os.environ", {"LOCALAPPDATA": str(self.profile)})
        profile.start()
        self.addCleanup(profile.stop)

    def create_project(self, name):
        reply = self.post("/api/project-create", {"name": name})
        self.assertEqual(reply["status"], 200, reply)
        project = reply["value"]["project"]
        self.assertEqual(project["name"], name)
        self.assertIsInstance(project["id"], str)
        self.assertTrue(project["id"])
        return project

    def test_create_list_and_reopen_projects_by_id(self):
        self.assertEqual(self.post("/api/projects"),
                         {"status": 200, "value": {"projects": []}})
        first = self.create_project("Study Planner")
        second = self.create_project("Lab Report")
        self.assertNotEqual(first["id"], second["id"])

        listed = self.post("/api/projects")
        self.assertEqual(listed["status"], 200, listed)
        self.assertCountEqual(
            [(item["id"], item["name"]) for item in listed["value"]["projects"]],
            [(first["id"], "Study Planner"), (second["id"], "Lab Report")],
        )
        for project in (first, second):
            with self.subTest(project=project["name"]):
                reopened = self.post("/api/project-open", {"id": project["id"]})
                self.assertEqual(reopened, {"status": 200, "value": {"project": project}})

    def test_other_profile_cannot_list_or_reopen_project(self):
        project = self.create_project("Study Planner")
        with patch.dict("os.environ", {"LOCALAPPDATA": str(self.other_profile)}):
            self.assertEqual(self.post("/api/projects"),
                             {"status": 200, "value": {"projects": []}})
            foreign = self.post("/api/project-open", {"id": project["id"]})
            self.assertEqual(foreign["status"], 404, foreign)

        reopened = self.post("/api/project-open", {"id": project["id"]})
        self.assertEqual(reopened, {"status": 200, "value": {"project": project}})

    def test_blank_name_is_rejected_without_creating_a_project(self):
        reply = self.post("/api/project-create", {"name": "   "})
        self.assertEqual(reply["status"], 400, reply)
        self.assertEqual(self.post("/api/projects"),
                         {"status": 200, "value": {"projects": []}})

    def test_project_routes_require_local_token_and_origin(self):
        for path, body in (
            ("/api/projects", {}),
            ("/api/project-create", {"name": "Study Planner"}),
            ("/api/project-open", {"id": "missing-project"}),
        ):
            for headers in ({"X-Study-Token": None}, {"Origin": "https://example.invalid"}):
                with self.subTest(path=path, headers=headers):
                    self.assertEqual(self.post(path, body, headers=headers)["status"], 403)
