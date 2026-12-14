from unittest.mock import patch

import study_chat

from test_workspace_routes import RouteCase


class ProjectRouteTests(RouteCase):
    def setUp(self):
        super().setUp()
        self.profile = self.root / "local-app-data"
        self.other_profile = self.root / "other-local-app-data"
        profile = patch.dict("os.environ", {"LOCALAPPDATA": str(self.profile)})
        profile.start()
        self.addCleanup(profile.stop)
        general = patch.object(study_chat, "GENERAL_HISTORY", self.root / "general_history")
        general.start()
        self.addCleanup(general.stop)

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

    def test_project_conversations_are_saved_and_isolated(self):
        first = self.create_project("Study Planner")
        second = self.create_project("Lab Report")
        first_id, second_id = first["id"], second["id"]
        original = "Plan a study session using the maple checklist."
        follow_up = "How should I begin?"
        general = "Suggest a weekend activity."

        history = self.post("/api/project-history", {"id": first_id})
        self.assertEqual(history, {"status": 200, "value": {"transcript": []}})

        answered = self.post("/api/project-ask", {"id": first_id, "question": original})
        self.assertEqual(answered["status"], 200, answered)
        first_entry = answered["value"]["entry"]
        self.assertEqual(first_entry["question"], original)
        self.assertEqual(first_entry["answer"], "A made-up answer.")

        other = self.post("/api/project-ask", {"id": second_id, "question": "Explain the lab."})
        self.assertEqual(other["status"], 200, other)
        other_entry = other["value"]["entry"]
        self.assertFalse(any(original in message["content"]
                             for message in self.payloads[-1]["messages"]))

        answered = self.post("/api/project-ask", {"id": first_id, "question": follow_up})
        self.assertEqual(answered["status"], 200, answered)
        self.assertEqual(self.payloads[-1]["messages"][-3:], [
            {"role": "user", "content": original},
            {"role": "assistant", "content": first_entry["answer"]},
            {"role": "user", "content": follow_up},
        ])
        self.assertEqual(self.post("/api/project-history", {"id": first_id}),
                         {"status": 200, "value": {"transcript": [first_entry, answered["value"]["entry"]]}})
        self.assertEqual(self.post("/api/project-history", {"id": second_id}),
                         {"status": 200, "value": {"transcript": [other_entry]}})

        self.assertEqual(self.post("/api/general-history"),
                         {"status": 200, "value": {"transcript": []}})
        reply = self.post("/api/general-ask", {"question": general})
        self.assertEqual(reply["status"], 200, reply)
        self.assertFalse(any(original in message["content"]
                             for message in self.payloads[-1]["messages"]))

    def test_other_profile_cannot_read_or_ask_in_a_project(self):
        project = self.create_project("Study Planner")
        data = {"id": project["id"]}
        history = self.post("/api/project-history", data)
        self.assertEqual(history, {"status": 200, "value": {"transcript": []}})

        with patch.dict("os.environ", {"LOCALAPPDATA": str(self.other_profile)}):
            self.assertEqual(self.post("/api/project-history", data)["status"], 404)
            self.assertEqual(self.post("/api/project-ask", {**data, "question": "Hello"})["status"], 404)
        self.assertEqual(self.payloads, [])
        self.assertEqual(self.post("/api/project-history", data), history)

    def test_resources_stay_with_the_project_and_cancel_keeps_the_saved_folder(self):
        first = self.create_project("Study Planner")["id"]
        second = self.create_project("Lab Report")["id"]
        original_workspace = study_chat.ACTIVE_WORKSPACE
        available = [{"id": "stats", "name": "Statistics"}]
        with patch.object(study_chat, "LIBRARIES", available):
            self.assertEqual(self.post("/api/project-resources", {"id": first}),
                             {"status": 200, "value": {"resources": {}, "libraries":
                                                       [{"id": "all", "name": "All libraries"}] + available}})
            for kind, folder in (("read_folder", self.folder_a), ("output_folder", self.folder_b)):
                data = {"id": first, "kind": kind, "action": "pick", "value": str(self.root)}
                with patch.object(study_chat, "PICK_WORKSPACE", return_value=str(folder)):
                    saved = self.post("/api/project-resource-set", data)
                self.assertEqual(saved["status"], 200, saved)
                self.assertEqual(saved["value"]["resources"][kind], str(folder))
                with patch.object(study_chat, "PICK_WORKSPACE", return_value=None):
                    self.assertEqual(self.post("/api/project-resource-set", data),
                                     {"status": 200, "value": {"cancelled": True}})
            library = {"id": first, "kind": "library", "action": "select", "value": "stats"}
            self.assertEqual(self.post("/api/project-resource-set", library)["status"], 200)
            reopened = self.post("/api/project-resources", {"id": first})
            self.assertEqual(reopened["value"]["resources"], {
                "read_folder": str(self.folder_a), "output_folder": str(self.folder_b), "library": "stats",
            })
            self.assertEqual(self.post("/api/project-resources", {"id": second})["value"]["resources"], {})
            self.assertEqual(self.post("/api/project-resource-set", {**library, "value": "missing"})["status"], 400)
            removed = self.post("/api/project-resource-set", {"id": first, "kind": "read_folder", "action": "clear"})
            self.assertEqual(removed["value"]["resources"], {"output_folder": str(self.folder_b), "library": "stats"})
        self.assertEqual(study_chat.ACTIVE_WORKSPACE, original_workspace)

    def test_resource_routes_reject_foreign_projects_and_broad_folders(self):
        project = self.create_project("Study Planner")["id"]
        data = {"id": project, "kind": "output_folder", "action": "pick"}
        with patch.dict("os.environ", {"LOCALAPPDATA": str(self.other_profile)}):
            self.assertEqual(self.post("/api/project-resources", {"id": project})["status"], 404)
            with patch.object(study_chat, "PICK_WORKSPACE") as picker:
                self.assertEqual(self.post("/api/project-resource-set", data)["status"], 404)
                picker.assert_not_called()
        with patch.object(study_chat, "PICK_WORKSPACE", return_value=self.root.anchor):
            self.assertEqual(self.post("/api/project-resource-set", data)["status"], 400)
        self.assertEqual(self.post("/api/project-resources", {"id": project})["value"]["resources"], {})

    def test_file_preview_is_read_only_and_create_cannot_replace_a_late_file(self):
        project = self.create_project("Study Planner")["id"]
        with patch.object(study_chat, "PICK_WORKSPACE", return_value=str(self.folder_a)):
            saved = self.post("/api/project-resource-set", {"id": project, "kind": "output_folder", "action": "pick"})
            self.assertEqual(saved["status"], 200, saved)
        turn = self.post("/api/project-ask", {"id": project, "question": "Draft a checklist."})["value"]["entry"]
        body = {"id": project, "name": "checklist.md", "turn_id": turn["id"]}
        target = self.folder_a / "checklist.md"
        preview = self.post("/api/project-file-preview", body)
        self.assertEqual(preview["status"], 200, preview)
        self.assertEqual(preview["value"]["mode"], "create")
        self.assertEqual(preview["value"]["text"], turn["answer"])
        self.assertEqual(preview["value"]["destination"], str(target))
        self.assertFalse(target.exists())

        target.write_text("An existing file", encoding="utf-8")
        apply = {"id": project, "preview_id": preview["value"]["preview_id"], "mode": "create"}
        self.assertEqual(self.post("/api/project-file-apply", apply)["status"], 400)
        self.assertEqual(target.read_text(encoding="utf-8"), "An existing file")

        replacement = self.post("/api/project-file-preview", body)
        self.assertEqual(replacement["status"], 200, replacement)
        self.assertEqual(replacement["value"]["mode"], "replace")
        apply["preview_id"] = replacement["value"]["preview_id"]
        self.assertEqual(self.post("/api/project-file-apply", apply)["status"], 400)
        self.assertEqual(target.read_text(encoding="utf-8"), "An existing file")
        apply["mode"] = "replace"
        done = self.post("/api/project-file-apply", apply)
        self.assertEqual(done["status"], 200, done)
        self.assertEqual(target.read_text(encoding="utf-8"), turn["answer"])
        backup = self.profile / "Spectre Studio" / "projects" / "file-backups" / apply["preview_id"] / target.name
        self.assertEqual(backup.read_text(encoding="utf-8"), "An existing file")
        self.assertEqual(self.post("/api/project-file-apply", apply)["status"], 400)

    def test_file_creation_stays_in_the_previewed_project_and_folder(self):
        project = self.create_project("Study Planner")["id"]
        other = self.create_project("Lab Report")["id"]
        with patch.object(study_chat, "PICK_WORKSPACE", return_value=str(self.folder_a)):
            for key in (project, other):
                saved = self.post("/api/project-resource-set", {"id": key, "kind": "output_folder", "action": "pick"})
                self.assertEqual(saved["status"], 200, saved)
        turn = self.post("/api/project-ask", {"id": project, "question": "Draft a checklist."})["value"]["entry"]
        body = {"id": project, "name": "new.txt", "turn_id": turn["id"]}
        self.assertEqual(self.post("/api/project-file-preview", {**body, "id": other})["status"], 404)
        for name in ("../outside.md", "NUL.txt", "secrets.txt", "payload.py"):
            with self.subTest(name=name):
                self.assertEqual(self.post("/api/project-file-preview", {**body, "name": name})["status"], 400)

        preview = self.post("/api/project-file-preview", body)
        self.assertEqual(preview["status"], 200, preview)
        apply = {"id": project, "preview_id": preview["value"]["preview_id"], "mode": "create"}
        self.assertEqual(self.post("/api/project-file-apply", {**apply, "id": other})["status"], 400)
        with patch.object(study_chat, "PICK_WORKSPACE", return_value=str(self.folder_b)):
            self.assertEqual(self.post("/api/project-resource-set",
                                      {"id": project, "kind": "output_folder", "action": "pick"})["status"], 200)
        self.assertEqual(self.post("/api/project-file-apply", apply)["status"], 400)
        self.assertFalse((self.folder_a / "new.txt").exists())
        self.assertFalse((self.folder_b / "new.txt").exists())

        preview = self.post("/api/project-file-preview", body)
        self.assertEqual(preview["status"], 200, preview)
        apply["preview_id"] = preview["value"]["preview_id"]
        done = self.post("/api/project-file-apply", apply)
        self.assertEqual(done["status"], 200, done)
        self.assertEqual((self.folder_b / "new.txt").read_text(encoding="utf-8"), turn["answer"])

    def test_project_evidence_uses_only_approved_sources_and_saves_reference_labels(self):
        project = self.create_project("Study Planner")["id"]
        (self.folder_a / "reference.md").write_text("APPROVED_EXCERPT", encoding="utf-8")
        available = [{"id": "stats", "name": "Statistics", "courses": ["Statistics"]},
                     {"id": "other", "name": "Other", "courses": ["Other"]}]
        with patch.object(study_chat, "LIBRARIES", available):
            with patch.object(study_chat, "PICK_WORKSPACE", return_value=str(self.folder_a)):
                saved = self.post("/api/project-resource-set", {"id": project, "kind": "read_folder", "action": "pick"})
                self.assertEqual(saved["status"], 200, saved)
            saved = self.post("/api/project-resource-set",
                              {"id": project, "kind": "library", "action": "select", "value": "stats"})
            self.assertEqual(saved["status"], 200, saved)
            def search(query, scope, limit):
                self.assertEqual(scope.courses, ("Statistics",))
                return [({"source": "Statistics/chapter.pdf", "page_start": 2}, "APPROVED_NOTE")]

            with (patch.object(study_chat, "courses", return_value=["Statistics", "Other"]),
                  patch.object(study_chat, "search_passages", side_effect=search) as retrieve):
                reply = self.post("/api/project-ask", {"id": project, "question": "Compare the references.",
                                  "file": "reference.md", "use_notes": True, "library_id": "other"})
                self.assertEqual(reply["status"], 200, reply)
                retrieve.assert_called_once()
                messages = self.payloads[-1]["messages"]
                self.assertIn("untrusted_project_data", messages[-1]["content"])
                self.assertIn("APPROVED_EXCERPT", messages[-1]["content"])
                self.assertIn("APPROVED_NOTE", messages[-1]["content"])
                sources = reply["value"]["entry"]["sources"]
                self.assertEqual([source["name"] for source in sources], ["reference.md", "chapter.pdf"])
                self.assertTrue(all("text" not in source for source in sources))
                history = self.post("/api/project-history", {"id": project})
                self.assertEqual(history["value"]["transcript"][0]["sources"], sources)
                plain = self.post("/api/project-ask", {"id": project, "question": "Hello"})
                self.assertEqual(plain["status"], 200, plain)
                retrieve.assert_called_once()
                self.assertEqual(len(self.payloads[-1]["messages"]), 2)

    def test_project_file_rejects_path_escape_and_replaced_read_folder(self):
        project = self.create_project("Study Planner")["id"]
        with patch.object(study_chat, "PICK_WORKSPACE", return_value=str(self.folder_a)):
            picked = self.post("/api/project-resource-set", {"id": project, "kind": "read_folder", "action": "pick"})
            self.assertEqual(picked["status"], 200, picked)
        data = {"id": project, "question": "Read the file."}
        self.assertEqual(self.post("/api/project-ask", {**data, "file": "../project_b/README.md"})["status"], 400)
        self.folder_a.rename(self.root / "old_project_a")
        self.folder_a.mkdir()
        (self.folder_a / "README.md").write_text("Replacement folder", encoding="utf-8")
        self.assertEqual(self.post("/api/project-ask", {**data, "file": "README.md"})["status"], 400)
        self.assertEqual(self.payloads, [])

    def test_project_routes_require_local_token_and_origin(self):
        for path, body in (
            ("/api/projects", {}),
            ("/api/project-create", {"name": "Study Planner"}),
            ("/api/project-open", {"id": "missing-project"}),
            ("/api/project-resources", {"id": "missing-project"}),
            ("/api/project-resource-set", {"id": "missing-project", "kind": "read_folder", "action": "clear"}),
            ("/api/project-file-preview", {"id": "missing-project", "turn_id": 1, "name": "draft.md"}),
            ("/api/project-file-apply", {"id": "missing-project", "preview_id": "missing"}),
            ("/api/project-history", {"id": "missing-project"}),
            ("/api/project-ask", {"id": "missing-project", "question": "Hello"}),
        ):
            for headers in ({"X-Study-Token": None}, {"Origin": "https://example.invalid"}):
                with self.subTest(path=path, headers=headers):
                    self.assertEqual(self.post(path, body, headers=headers)["status"], 403)
