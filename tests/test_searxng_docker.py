"""SearXNG container control tests. A fake docker command records every call; nothing runs."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import searxng_docker as sd


class FakeDocker:
    """Answers docker commands from a table of (first args) -> (code, stdout, stderr)."""

    def __init__(self, engine=True, container=None, image=True):
        self.calls = []
        self.engine, self.container, self.image = engine, container, image

    def __call__(self, args, timeout):
        self.calls.append(list(args))
        command = args[1:]
        if command[:1] == ["info"]:
            return (0, "29.10.1\n", "") if self.engine else (1, "", "Cannot connect to the Docker daemon")
        if command[:2] == ["container", "inspect"]:
            if self.container is None:
                return 1, "", "Error: No such container: spectre-searxng"
            return 0, self.container + "\n", ""
        if command[:2] == ["image", "inspect"]:
            return (0, "[]", "") if self.image else (1, "", "No such image")
        if command[:1] == ["pull"]:
            self.image = True
            return 0, "pulled", ""
        if command[:1] == ["create"]:
            self.container = "created"
            return 0, "abc123\n", ""
        if command[:1] == ["start"]:
            self.container = "running"
            return 0, sd.CONTAINER + "\n", ""
        if command[:1] == ["stop"]:
            self.container = "exited"
            return 0, sd.CONTAINER + "\n", ""
        return 1, "", "unexpected command"

    def commands(self):
        return [call[1] if call[1] not in ("container", "image") else " ".join(call[1:3]) for call in self.calls]


class DockerCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.folder = self.base / "Spectre Studio" / "searxng"
        patcher = patch.object(sd, "docker_path", return_value="C:/fake/docker.exe")
        patcher.start()
        self.addCleanup(patcher.stop)


class FindDocker(unittest.TestCase):
    def test_finds_docker_on_path_or_in_its_install_folders(self):
        with patch("shutil.which", return_value="C:/on/path/docker.exe") as which:
            self.assertEqual(sd.docker_path(), "C:/on/path/docker.exe")
        # Not the extensionless shell script that sits beside docker.exe.
        self.assertEqual(which.call_args.args[0], "docker.exe" if sd.os.name == "nt" else "docker")
        with tempfile.TemporaryDirectory() as program_files:
            installed = Path(program_files) / "Docker" / "Docker" / "resources" / "bin" / "docker.exe"
            installed.parent.mkdir(parents=True)
            installed.write_bytes(b"")
            with patch("shutil.which", return_value=None), \
                    patch.dict("os.environ", {"ProgramFiles": program_files, "LOCALAPPDATA": program_files}):
                self.assertEqual(Path(sd.docker_path()), installed)
            with patch("shutil.which", return_value=None), \
                    patch.dict("os.environ", {"ProgramFiles": str(Path(program_files) / "none"),
                                              "LOCALAPPDATA": str(Path(program_files) / "none")}):
                self.assertIsNone(sd.docker_path())


class State(DockerCase):
    def test_docker_missing(self):
        with patch.object(sd, "docker_path", return_value=None):
            self.assertEqual(sd.state(FakeDocker()), {"docker": "missing", "searxng": "unknown"})

    def test_docker_not_running(self):
        self.assertEqual(sd.state(FakeDocker(engine=False)), {"docker": "stopped", "searxng": "unknown"})

    def test_container_states(self):
        for container, expected in ((None, "not_set_up"), ("running", "running"), ("exited", "stopped"),
                                    ("created", "stopped"), ("restarting", "starting"), ("weird", "stopped")):
            with self.subTest(container=container):
                self.assertEqual(sd.state(FakeDocker(container=container)),
                                 {"docker": "running", "searxng": expected})


class Setup(DockerCase):
    def test_setup_writes_settings_pulls_pinned_image_and_binds_to_this_pc_only(self):
        docker = FakeDocker(image=False)
        result = sd.setup(self.folder, docker)
        self.assertEqual(result, {"docker": "running", "searxng": "stopped"})
        pull = next(call for call in docker.calls if call[1] == "pull")
        self.assertEqual(pull[2], sd.IMAGE)
        self.assertIn("@sha256:", sd.IMAGE)
        create = next(call for call in docker.calls if call[1] == "create")
        self.assertEqual(create[create.index("--name") + 1], sd.CONTAINER)
        self.assertEqual(create[create.index("-p") + 1], "127.0.0.1:8888:8080")
        self.assertEqual(create[create.index("-v") + 1], f"{self.folder}:/etc/searxng")
        self.assertEqual(create[-1], sd.IMAGE)
        self.assertNotIn("--privileged", create)
        settings = (self.folder / "settings.yml").read_text(encoding="utf-8")
        self.assertIn("use_default_settings: true", settings)
        self.assertIn("- json", settings)
        self.assertIn("limiter: false", settings)
        self.assertRegex(settings, r'secret_key: "[0-9a-f]{64}"')

    def test_setup_keeps_an_existing_settings_file_and_skips_a_present_image(self):
        self.folder.mkdir(parents=True)
        (self.folder / "settings.yml").write_text("mine: true\n", encoding="utf-8")
        docker = FakeDocker(image=True)
        sd.setup(self.folder, docker)
        self.assertEqual((self.folder / "settings.yml").read_text(encoding="utf-8"), "mine: true\n")
        self.assertNotIn("pull", docker.commands())

    def test_setup_needs_docker_running_and_no_container_yet(self):
        with self.assertRaisesRegex(sd.DockerProblem, "Docker Desktop"):
            sd.setup(self.folder, FakeDocker(engine=False))
        self.assertFalse(self.folder.exists())
        docker = FakeDocker(container="exited")
        with self.assertRaisesRegex(sd.DockerProblem, "already set up"):
            sd.setup(self.folder, docker)
        self.assertNotIn("create", docker.commands())

    def test_failed_pull_is_explained(self):
        docker = FakeDocker(image=False)
        original = docker.__call__

        def failing(args, timeout):
            if args[1] == "pull":
                docker.calls.append(list(args))
                return 1, "", "network unreachable"
            return original(args, timeout)

        with self.assertRaisesRegex(sd.DockerProblem, "download"):
            sd.setup(self.folder, failing)


class StartStop(DockerCase):
    def test_start_and_stop_use_only_the_spectre_container(self):
        docker = FakeDocker(container="exited")
        self.assertEqual(sd.start(docker), {"docker": "running", "searxng": "running"})
        self.assertEqual(sd.stop(docker), {"docker": "running", "searxng": "stopped"})
        self.assertEqual([call[1:] for call in docker.calls if call[1] in ("start", "stop")],
                         [["start", sd.CONTAINER], ["stop", sd.CONTAINER]])

    def test_start_explains_missing_setup_and_stopped_docker(self):
        with self.assertRaisesRegex(sd.DockerProblem, "Set up"):
            sd.start(FakeDocker(container=None))
        with self.assertRaisesRegex(sd.DockerProblem, "Docker Desktop"):
            sd.start(FakeDocker(engine=False))

    def test_a_hung_docker_command_is_reported(self):
        def hung(args, timeout):
            raise sd.subprocess.TimeoutExpired(args, timeout)

        self.assertEqual(sd.state(hung), {"docker": "stopped", "searxng": "unknown"})


class DockerDesktop(unittest.TestCase):
    def test_opens_docker_desktop_when_installed(self):
        with tempfile.TemporaryDirectory() as program_files:
            app = Path(program_files) / "Docker" / "Docker" / "Docker Desktop.exe"
            app.parent.mkdir(parents=True)
            app.write_bytes(b"")
            with patch.dict("os.environ", {"ProgramFiles": program_files, "LOCALAPPDATA": program_files}), \
                    patch.object(sd.subprocess, "Popen") as popen:
                sd.open_docker_desktop()
            self.assertEqual(Path(popen.call_args.args[0][0]), app)
            with patch.dict("os.environ", {"ProgramFiles": str(Path(program_files) / "none"),
                                           "LOCALAPPDATA": str(Path(program_files) / "none")}):
                with self.assertRaisesRegex(sd.DockerProblem, "isn’t installed"):
                    sd.open_docker_desktop()


if __name__ == "__main__":
    unittest.main()
