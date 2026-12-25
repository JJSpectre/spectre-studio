"""Ask before running (C9): the assistant proposes commands, the student runs each one once.

Run from the project folder:  python -m unittest discover -s tests -v
Everything happens in temporary folders with a fake model and a temporary saved_chats. The only
programs started are this Python running short `-c` snippets (and taskkill to stop them); nothing
touches the real notes, index, saved chats or LM Studio.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import study_chat  # noqa: E402
import workspace_runner  # noqa: E402
from test_workspace_routes import RouteCase  # noqa: E402

PYTHON_DIR = str(Path(sys.executable).parent)


def finish(run, seconds=20):
    deadline = time.monotonic() + seconds
    while (snapshot := run.snapshot())["state"] == "running":
        if time.monotonic() > deadline:
            run.stop()
            raise AssertionError("The command did not finish: " + snapshot["output"][-300:])
        time.sleep(0.05)
    return snapshot


def alive(pid):
    found = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"], capture_output=True,
                           text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    return f'"{pid}"' in found


class RunnerCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="spectre-run-test-")
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve() / "project"
        self.folder.mkdir()
        environment = mock.patch.dict(os.environ, {"PATH": PYTHON_DIR + os.pathsep + os.environ.get("PATH", ""),
                                                   "SPECTRE_TEST_API_KEY": "made-up-secret",
                                                   "SPECTRE_TEST_VISIBLE": "shown"})
        environment.start()
        self.addCleanup(environment.stop)

    def check(self, text):
        return workspace_runner.check_command(self.folder, text)

    def run_command(self, text, **options):
        run = workspace_runner.CommandRun(self.folder, self.check(text), **options)
        self.addCleanup(run.stop)
        return finish(run)


class Checks(RunnerCase):
    def test_a_program_on_path_is_resolved_and_split_like_windows(self):
        checked = self.check('python -m unittest discover -s "my tests" -p test_*.py')
        self.assertEqual(Path(checked["program"]).name.lower(), "python.exe")
        self.assertTrue(Path(checked["program"]).is_absolute())
        self.assertEqual(checked["argv"][1:], ["-m", "unittest", "discover", "-s", "my tests", "-p", "test_*.py"])

    def test_the_microsoft_store_shortcut_is_not_taken_for_python(self):
        # Windows puts a python.exe here that only opens the Store, often before the real one on PATH.
        shortcuts = self.folder.parent / "Microsoft" / "WindowsApps"
        real, tool = self.folder.parent / "Python312", self.folder.parent / "tools"
        for folder, name in ((shortcuts, "python.exe"), (shortcuts, "winget.exe"), (real, "python.exe"),
                             (tool, "winget.exe")):
            folder.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(b"")
        with mock.patch.dict(os.environ, {"PATH": os.pathsep.join(map(str, (shortcuts, real, tool)))}):
            self.assertEqual(self.check("python -V")["program"], str(real / "python.exe"))
            self.assertEqual(self.check("winget -v")["program"], str(shortcuts / "winget.exe"))   # other names as before
        with mock.patch.dict(os.environ, {"PATH": str(shortcuts)}):
            # No other Python on PATH: the one Spectre Studio itself was installed with.
            self.assertEqual(self.check("python -V")["program"], str(Path(sys._base_executable).resolve()))

    def test_chaining_redirection_and_variables_are_refused(self):
        for text in ("python -V && del x", "python -V | more", "python -V > out.txt", "python -V; dir",
                     "python -V < in.txt", "python %PATH%", "python ^-V", "python -c `x`", "python -V\ndir"):
            with self.subTest(text=text), self.assertRaisesRegex(workspace_runner.CommandProblem, "one program"):
                self.check(text)

    def test_shells_and_launchers_are_refused(self):
        for text in ("cmd /c dir", "powershell -c ls", "PowerShell.exe ls", "pwsh", "bash -c ls", "wsl ls",
                     "start notepad", "wscript x.vbs", "rundll32 x"):
            with self.subTest(text=text), self.assertRaisesRegex(workspace_runner.CommandProblem, "shell"):
                self.check(text)

    def test_programs_are_named_not_pathed_and_never_come_from_the_folder(self):
        for text in (r".\tool.exe", r"C:\Windows\System32\where.exe", "../python", "scripts/run"):
            with self.subTest(text=text), self.assertRaisesRegex(workspace_runner.CommandProblem, "PATH"):
                self.check(text)
        planted = self.folder / "bin"
        planted.mkdir()
        (planted / "planted-tool.exe").write_bytes(b"MZ made up")
        with mock.patch.dict(os.environ, {"PATH": str(planted) + os.pathsep + os.environ["PATH"]}):
            with self.assertRaisesRegex(workspace_runner.CommandProblem, "inside the folder"):
                self.check("planted-tool")
        with self.assertRaisesRegex(workspace_runner.CommandProblem, "isn't on your PATH"):
            self.check("no-such-program-4e1d")

    def test_unclosed_quotes_empty_and_long_commands_are_refused(self):
        for text in ('python -c "print(1)', "   ", "python " + "x" * 1000):
            with self.subTest(text=text[:20]), self.assertRaises(workspace_runner.CommandProblem):
                self.check(text)


class Running(RunnerCase):
    def test_output_exit_code_and_folder(self):
        done = self.run_command("python -c \"print(__import__('os').getcwd())\"")
        self.assertEqual((done["state"], done["exit_code"]), ("finished", 0))
        self.assertEqual(Path(done["output"].strip()), self.folder)
        self.assertEqual(self.run_command('python -c "raise SystemExit(3)"')["exit_code"], 3)

    def test_secrets_are_left_out_of_the_environment(self):
        done = self.run_command("python -c \"print(__import__('os').environ.get('SPECTRE_TEST_API_KEY'), "
                                "__import__('os').environ.get('SPECTRE_TEST_VISIBLE'))\"")
        self.assertEqual(done["output"].strip(), "None shown")

    def test_there_is_no_keyboard_input(self):
        done = self.run_command('python -c "input()"')
        self.assertEqual(done["exit_code"], 1)
        self.assertIn("EOFError", done["output"])

    def test_long_output_keeps_the_end(self):
        done = self.run_command("python -c \"print('a'*30000+'THE-END')\"")
        self.assertTrue(done["truncated"])
        self.assertLessEqual(len(done["output"]), workspace_runner.OUTPUT_LIMIT)
        self.assertTrue(done["output"].rstrip().endswith("THE-END"))

    def test_the_time_limit_stops_it(self):
        started = time.monotonic()
        done = self.run_command("python -c \"__import__('time').sleep(30)\"", timeout=1)
        self.assertEqual(done["state"], "timed_out")
        self.assertLess(time.monotonic() - started, 10)

    def test_stop_ends_the_program_and_what_it_started(self):
        (self.folder / "parent.py").write_text(
            "import subprocess, sys, time\n"
            "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
            "print(child.pid, flush=True)\n"
            "time.sleep(60)\n", encoding="utf-8")
        run = workspace_runner.CommandRun(self.folder, self.check("python parent.py"))
        self.addCleanup(run.stop)
        deadline = time.monotonic() + 15
        while not run.snapshot()["output"].strip():
            self.assertLess(time.monotonic(), deadline, "The parent did not start its child")
            time.sleep(0.05)
        child = int(run.snapshot()["output"].split()[0])
        self.assertTrue(alive(child))
        run.stop()
        done = finish(run)
        self.assertEqual(done["state"], "stopped")
        deadline = time.monotonic() + 10
        while alive(child):
            self.assertLess(time.monotonic(), deadline, "The child kept running after Stop")
            time.sleep(0.1)


class CommandRoutes(RouteCase):
    def setUp(self):
        super().setUp()
        environment = mock.patch.dict(os.environ, {"PATH": PYTHON_DIR + os.pathsep + os.environ.get("PATH", "")})
        environment.start()
        self.addCleanup(environment.stop)
        self.workspace = self.pick(self.folder_a)

    def fake_model(self, calls):
        """The first round asks for these tool calls; the next round answers."""
        def stream(payload, started, tokens, stats=None):
            self.payloads.append(json.loads(json.dumps(payload)))
            if calls and not any(message["role"] == "tool" for message in payload["messages"]):
                return "", "", calls, "tool_calls", tokens + 1
            return "Run it and ask me about the output.", "", [], "stop", tokens + 1
        return mock.patch.object(study_chat, "stream_completion", side_effect=stream)

    @staticmethod
    def command_call(command, index=0):
        return {"id": f"c{index}", "name": "propose_command", "arguments": json.dumps({"command": command})}

    def ask(self, permission="run", calls=None, **fields):
        with self.fake_model(calls if calls is not None else [self.command_call('python -c "print(42)"')]):
            return self.post("/api/code-ask", {"question": "Run the tests.", "workspace_id": self.workspace,
                                               "use_tools": True, "permission": permission, **fields})

    def wait(self, command_id):
        deadline = time.monotonic() + 20
        while (sent := self.post("/api/code-command", {"command_id": command_id}))["value"].get("state") == "running":
            self.assertLess(time.monotonic(), deadline, "The command did not finish")
            time.sleep(0.05)
        return sent

    def test_run_permission_offers_commands_and_edits(self):
        sent = self.ask()
        self.assertEqual(sent["status"], 200, sent)
        offered = {tool["function"]["name"] for tool in self.payloads[0]["tools"]}
        self.assertTrue({"propose_command", "propose_edit"} <= offered)
        self.assertIn("Never claim a command ran", self.payloads[0]["messages"][0]["content"])
        [command] = sent["value"]["commands"]
        self.assertEqual((command["command"], command["state"]), ('python -c "print(42)"', "proposed"))
        self.assertEqual(Path(command["program"]).name.lower(), "python.exe")
        self.assertEqual(sent["value"]["file_activity"][-1]["tool"], "propose_command")

    def test_other_levels_do_not_offer_commands(self):
        for permission in ("read", "edit"):
            self.payloads.clear()
            sent = self.ask(permission=permission)
            self.assertNotIn("propose_command", {tool["function"]["name"] for tool in self.payloads[0]["tools"]})
            self.assertEqual(sent["value"].get("commands", []), [])
            self.assertEqual(sent["value"]["file_activity"][-1]["refused"], "Unsupported workspace request.")
        sent = self.post("/api/code-ask", {"question": "Hi", "permission": "run"})
        self.assertEqual((sent["status"], sent["value"]["error"]),
                         (400, "Choose a folder and a model with tool use to propose commands."))

    def test_refused_commands_and_the_limit_of_two(self):
        sent = self.ask(calls=[self.command_call("cmd /c dir", 0), self.command_call('python -c "print(1)"', 1),
                               self.command_call('python -c "print(2)"', 2), self.command_call('python -c "print(3)"', 3)])
        commands = sent["value"]["commands"]
        self.assertEqual([item["state"] for item in commands], ["refused", "proposed", "proposed"])
        self.assertIn("shell", commands[0]["reason"])
        self.assertNotIn("id", commands[0])
        self.assertEqual(sent["value"]["file_activity"][-1]["refused"], "Command proposal limit reached.")

    def test_run_once_then_the_output_goes_with_the_next_question_only(self):
        first = self.ask(calls=[self.command_call("python -c \"print('marker-77c1')\"")])
        command = first["value"]["commands"][0]
        started = self.post("/api/code-run", {"command_id": command["id"]})
        self.assertEqual(started["status"], 200, started)
        done = self.wait(command["id"])["value"]
        self.assertEqual((done["state"], done["exit_code"]), ("finished", 0))
        self.assertIn("marker-77c1", done["output"])
        again = self.post("/api/code-run", {"command_id": command["id"]})
        self.assertEqual(again["value"]["error"], "This command already ran. Ask again to run it again.")
        chat = first["value"]["chat"]["id"]
        self.payloads.clear()
        self.ask(calls=[], chat=chat, question="What did it print?")
        sent = json.dumps(self.payloads[0]["messages"])
        self.assertIn("untrusted_command_output", sent)
        self.assertIn("marker-77c1", sent)
        self.payloads.clear()
        self.ask(calls=[], chat=chat, question="And now?")
        self.assertNotIn("marker-77c1", json.dumps(self.payloads[0]["messages"]))

    def test_decline_stop_and_a_changed_folder(self):
        sent = self.ask(calls=[self.command_call('python -c "print(1)"', 0),
                               self.command_call("python -c \"__import__('time').sleep(30)\"", 1)])
        first, second = sent["value"]["commands"]
        self.assertEqual(self.post("/api/code-decline", {"command_id": first["id"]})["value"]["state"], "declined")
        self.assertEqual(self.post("/api/code-run", {"command_id": first["id"]})["value"]["error"],
                         "This command was declined.")
        self.post("/api/code-run", {"command_id": second["id"]})
        self.assertEqual(self.post("/api/code-stop", {"command_id": second["id"]})["status"], 200)
        self.assertEqual(self.wait(second["id"])["value"]["state"], "stopped")
        third = self.ask()["value"]["commands"][0]
        self.pick(self.folder_b)
        self.assertEqual(self.post("/api/code-run", {"command_id": third["id"]})["value"]["error"],
                         "Choose the folder again before running this command.")
        self.assertEqual(self.post("/api/code-run", {"command_id": "nope"})["value"]["error"],
                         "That command isn't available anymore. Ask again.")

    def test_saved_chats_keep_the_outcome_never_the_output(self):
        # The program prints the marker reversed, so the saved command text never contains the output.
        sent = self.ask(calls=[self.command_call(
            "python -c \"__import__('sys').exit(print('planted-output-9b2e'[::-1]) or 2)\"")])
        command = sent["value"]["commands"][0]
        self.post("/api/code-run", {"command_id": command["id"]})
        self.assertIn("e2b9-tuptuo-detnalp", self.wait(command["id"])["value"]["output"])
        [path] = list(self.chats.glob("*.json"))
        raw = path.read_text(encoding="utf-8")
        self.assertNotIn("e2b9-tuptuo-detnalp", raw)
        saved = json.loads(raw)["turns"][0]["commands"][0]
        self.assertEqual({key: saved[key] for key in ("id", "command", "state", "exit_code")},
                         {"id": command["id"], "command": command["command"], "state": "finished", "exit_code": 2})
        self.assertNotIn("output", saved)
        self.assertNotIn("program", saved)


if __name__ == "__main__":
    unittest.main()
