"""Set up, start and stop the SearXNG container that Spectre Studio's web search uses.

Docker Desktop runs the container. It's reachable only from this PC (127.0.0.1:8888), its
settings live in the Windows profile, and the image is pinned by digest.
"""
import os
import secrets
import shutil
import subprocess
import threading
from pathlib import Path

CONTAINER = "spectre-searxng"
IMAGE = ("searxng/searxng:2026.12.12-24d2ed53d"
         "@sha256:2c7656ab9a5f6d50783c9345174d126c070de859ac784045b603b90db7effcd0")
IMAGE_MB = 101  # compressed download size reported by Docker Hub
PORT = "127.0.0.1:8888:8080"
QUICK = 20
PULL = 900
_LOCK = threading.RLock()


class DockerProblem(Exception):
    """A plain-language reason SearXNG couldn't be set up, started or stopped."""


def _install_folders():
    folders = []
    for variable, parts in (("ProgramFiles", ("Docker", "Docker")), ("LOCALAPPDATA", ("Programs", "DockerDesktop"))):
        root = os.environ.get(variable)
        if root:
            folders.append(Path(root, *parts))
    return folders


def docker_path():
    """The docker command: on PATH, or in Docker Desktop's install folder (PATH can be stale after installing)."""
    # On Windows ask for docker.exe: Python 3.12's which() can also return the extensionless shell script
    # that sits beside it, which can't be run directly.
    found = shutil.which("docker.exe" if os.name == "nt" else "docker")
    if found:
        return found
    for folder in _install_folders():
        candidate = folder / "resources" / "bin" / "docker.exe"
        if candidate.is_file():
            return str(candidate)
    return None


def _run(args, timeout):
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    done = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, creationflags=flags)
    return done.returncode, done.stdout, done.stderr


def _docker(runner, *args, timeout=QUICK):
    executable = docker_path()
    if executable is None:
        raise DockerProblem("Docker Desktop isn’t installed.")
    try:
        return (runner or _run)([executable, *args], timeout)
    except subprocess.TimeoutExpired:
        raise DockerProblem("Docker didn’t answer in time.") from None
    except OSError:
        raise DockerProblem("Docker couldn’t be run.") from None


def state(runner=None):
    """{"docker": missing|stopped|running, "searxng": unknown|not_set_up|stopped|starting|running}."""
    if docker_path() is None:
        return {"docker": "missing", "searxng": "unknown"}
    try:
        code, _, _ = _docker(runner, "info", "--format", "{{.ServerVersion}}")
        if code != 0:
            return {"docker": "stopped", "searxng": "unknown"}
        code, out, _ = _docker(runner, "container", "inspect", "-f", "{{.State.Status}}", CONTAINER)
    except DockerProblem:
        return {"docker": "stopped", "searxng": "unknown"}
    if code != 0:
        return {"docker": "running", "searxng": "not_set_up"}
    status = out.strip()
    if status == "running":
        searxng = "running"
    elif status == "restarting":
        searxng = "starting"
    else:
        searxng = "stopped"
    return {"docker": "running", "searxng": searxng}


def _require_docker(runner):
    current = state(runner)
    if current["docker"] == "missing":
        raise DockerProblem("Docker Desktop isn’t installed.")
    if current["docker"] != "running":
        raise DockerProblem("Docker Desktop isn’t running. Open it, wait until it says it’s running, then try again.")
    return current


def _settings_text():
    return ("# Written by Spectre Studio. SearXNG on this PC, for Spectre Studio's web search.\n"
            "use_default_settings: true\n"
            "server:\n"
            f'  secret_key: "{secrets.token_hex(32)}"\n'
            "  limiter: false\n"
            "  image_proxy: false\n"
            "search:\n"
            "  formats:\n"
            "    - html\n"
            "    - json\n")


def setup(folder, runner=None):
    """Write settings.yml (kept if present), pull the pinned image if needed, and create the container."""
    folder = Path(folder)
    with _LOCK:
        if _require_docker(runner)["searxng"] != "not_set_up":
            raise DockerProblem("SearXNG is already set up.")
        try:
            folder.mkdir(parents=True, exist_ok=True)
            settings = folder / "settings.yml"
            if not settings.exists():
                with settings.open("x", encoding="utf-8") as output:
                    output.write(_settings_text())
        except OSError:
            raise DockerProblem("SearXNG’s settings file couldn’t be written.") from None
        code, _, _ = _docker(runner, "image", "inspect", IMAGE)
        if code != 0:
            code, _, _ = _docker(runner, "pull", IMAGE, timeout=PULL)
            if code != 0:
                raise DockerProblem("The SearXNG image couldn’t be downloaded. Check the internet connection "
                                    "and try again.")
        code, _, error = _docker(runner, "create", "--name", CONTAINER, "--restart", "no", "-p", PORT,
                                 "-v", f"{folder}:/etc/searxng", "-e", "SEARXNG_BASE_URL=http://127.0.0.1:8888/",
                                 IMAGE)
        if code != 0:
            raise DockerProblem("The SearXNG container couldn’t be created.")
        return state(runner)


def start(runner=None):
    with _LOCK:
        current = _require_docker(runner)
        if current["searxng"] == "not_set_up":
            raise DockerProblem("SearXNG isn’t set up yet. Use Set up SearXNG on the Engine page.")
        if current["searxng"] != "running":
            code, _, _ = _docker(runner, "start", CONTAINER)
            if code != 0:
                raise DockerProblem("SearXNG couldn’t be started.")
        return state(runner)


def stop(runner=None):
    with _LOCK:
        current = _require_docker(runner)
        if current["searxng"] in ("running", "starting"):
            code, _, _ = _docker(runner, "stop", CONTAINER, timeout=60)
            if code != 0:
                raise DockerProblem("SearXNG couldn’t be stopped.")
        return state(runner)


def open_docker_desktop():
    """Open Docker Desktop, so its engine starts. It takes a while; the page checks again."""
    for folder in _install_folders():
        app = folder / "Docker Desktop.exe"
        if app.is_file():
            flags = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else 0
            try:
                subprocess.Popen([str(app)], creationflags=flags, close_fds=True)
            except OSError:
                raise DockerProblem("Docker Desktop couldn’t be opened.") from None
            return
    raise DockerProblem("Docker Desktop isn’t installed.")
