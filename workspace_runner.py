"""Commands the student approves (C9, "Ask before running").

check_command turns the assistant's proposed command into one program and its arguments, or refuses
it, before the student is asked: no shell, no chaining or redirection, and the program is looked up on
PATH by name, never inside the chosen folder. CommandRun starts it only after the student clicks Run
once: in the chosen folder, with no keyboard input, without environment variables that look like
secrets, for at most two minutes, keeping the last 20,000 characters of output. Stop ends the program
and everything it started.
"""

import codecs
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

TIME_LIMIT = 120
OUTPUT_LIMIT = 20_000
MAX_COMMAND_CHARS = 1000
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
NEW_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
PROGRAM_EXTENSIONS = (".exe", ".com", ".bat", ".cmd")
# Shells and programs whose job is to start other programs or scripts. Allowing them would let one
# approved command hide others.
SHELLS = {"cmd", "command", "powershell", "powershell_ise", "pwsh", "bash", "sh", "zsh", "fish", "wsl",
          "wslhost", "start", "wt", "conhost", "wscript", "cscript", "mshta", "rundll32", "regsvr32", "runas",
          "explorer", "schtasks", "at", "forfiles", "msiexec", "cmstp", "certutil", "bitsadmin"}
FORBIDDEN = re.compile(r"[&|<>;^%`\r\n]")
SECRET_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH|COOKIE|PRIVATE", re.IGNORECASE)


class CommandProblem(ValueError):
    """A command that won't be run. The message is safe to show and has no full path."""


def _split(text):
    """Split like a Windows command line: spaces separate, double quotes group, nothing escapes."""
    parts, current, quoted, started = [], [], False, False
    for character in text:
        if character == '"':
            quoted, started = not quoted, True
        elif character.isspace() and not quoted:
            if started:
                parts.append("".join(current))
                current, started = [], False
        else:
            current.append(character)
            started = True
    if quoted:
        raise CommandProblem("The command has an unclosed quote.")
    if started:
        parts.append("".join(current))
    return parts


def _inside(path, folder):
    try:
        return Path(path).resolve().is_relative_to(Path(folder).resolve())
    except OSError:
        return True   # can't tell, so treat it as inside


def _search_path(workspace):
    """PATH folders that are absolute and outside the chosen folder."""
    found = []
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        entry = entry.strip().strip('"')
        if entry and os.path.isabs(entry) and not _inside(entry, workspace):
            found.append(entry)
    return found


def check_command(workspace, text):
    """The program to start and its arguments, or CommandProblem. Starts nothing."""
    if not isinstance(text, str) or not text.strip():
        raise CommandProblem("The command is empty.")
    if len(text) > MAX_COMMAND_CHARS:
        raise CommandProblem("A command can be at most 1,000 characters.")
    if FORBIDDEN.search(text):
        raise CommandProblem("A command runs one program without a shell, so &&, |, >, <, ;, ^, % "
                             "and ` aren't allowed.")
    argv = _split(text.strip())
    name = argv[0]
    stem, extension = os.path.splitext(name.lower())
    if stem in SHELLS:
        raise CommandProblem("Shells and launchers such as cmd, PowerShell, bash, wsl or start can't be run: "
                             "a command runs one program without a shell.")
    if any(mark in name for mark in ("\\", "/", ":")) or name in (".", ".."):
        raise CommandProblem("Name a program on your PATH, such as python, not a path to one.")
    if extension and extension not in PROGRAM_EXTENSIONS:
        raise CommandProblem("Only programs (.exe, .com, .bat or .cmd) can be run.")
    names = [name] if extension else [stem + suffix for suffix in PROGRAM_EXTENSIONS]
    folders = [folder.strip().strip('"') for folder in os.environ.get("PATH", "").split(os.pathsep)]
    if stem in ("python", "python3"):
        # The python.exe in WindowsApps is usually a shortcut that only opens the Microsoft Store. Use another
        # Python on PATH, or the one Spectre Studio was installed with.
        folders = [folder for folder in folders if not folder.lower().rstrip("\\").endswith(r"\microsoft\windowsapps")]
        folders.append(os.path.dirname(sys._base_executable))
        names.append("python.exe")
    for folder in folders:
        if not folder or not os.path.isabs(folder):
            continue
        for candidate in names:
            program = os.path.join(folder, candidate)
            if os.path.isfile(program):
                if _inside(program, workspace):
                    raise CommandProblem(f"{name} would come from inside the folder, so it isn't run. "
                                         "Only programs installed elsewhere on your PATH can run.")
                return {"argv": argv, "program": str(Path(program).resolve()), "command": text.strip()}
    raise CommandProblem(f"{name} isn't on your PATH.")


def clean_environment(workspace):
    """This PC's environment without secret-looking variables or PATH entries inside the folder."""
    environment = {name: value for name, value in os.environ.items() if not SECRET_NAME.search(name)}
    environment["PATH"] = os.pathsep.join(_search_path(workspace))
    environment["NoDefaultCurrentDirectoryInExePath"] = "1"   # cmd won't run programs from the folder
    return environment


def _taskkill():
    return os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "taskkill.exe")


class CommandRun:
    """One approved command, running in the background. snapshot() reports it; stop() ends it."""

    def __init__(self, workspace, checked, timeout=TIME_LIMIT):
        self._lock = threading.Lock()
        self._output, self._truncated = "", False
        self._state, self._exit_code, self._stop_asked = "running", None, False
        self._started, self._ended = time.monotonic(), None
        try:
            self._process = subprocess.Popen(
                [checked["program"], *checked["argv"][1:]], cwd=str(workspace), env=clean_environment(workspace),
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                creationflags=NO_WINDOW | NEW_GROUP,
            )
        except OSError:
            self._process = None
            self._state, self._output, self._ended = "failed", "The program couldn't start.", time.monotonic()
            return
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()
        threading.Thread(target=self._watch, args=(timeout,), daemon=True).start()

    def _read(self):
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        stream = self._process.stdout
        while True:
            data = stream.read1(4096)
            text = decoder.decode(data, final=not data).replace("\r\n", "\n")
            with self._lock:
                self._output += text
                if len(self._output) > OUTPUT_LIMIT:
                    self._output, self._truncated = self._output[-OUTPUT_LIMIT:], True
            if not data:
                return

    def _kill_tree(self):
        try:
            subprocess.run([_taskkill(), "/PID", str(self._process.pid), "/T", "/F"], capture_output=True,
                           timeout=15, creationflags=NO_WINDOW)
        except (OSError, subprocess.SubprocessError):
            pass
        try:
            self._process.kill()
        except OSError:
            pass

    def _watch(self, timeout):
        timed_out = False
        try:
            self._process.wait(timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            self._kill_tree()
            self._process.wait()
        self._reader.join(3)
        if self._reader.is_alive():   # something it started still holds the output open
            self._kill_tree()
            self._reader.join(3)
        with self._lock:
            self._exit_code, self._ended = self._process.returncode, time.monotonic()
            self._state = "timed_out" if timed_out else "stopped" if self._stop_asked else "finished"

    def stop(self):
        with self._lock:
            if self._state != "running" or self._process is None:
                return
            self._stop_asked = True
        self._kill_tree()

    def snapshot(self):
        with self._lock:
            return {"state": self._state, "output": self._output, "truncated": self._truncated,
                    "exit_code": self._exit_code,
                    "seconds": round((self._ended or time.monotonic()) - self._started, 1)}
