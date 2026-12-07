"""Model backends for the Engine page. No web code.

A backend lists installed chat models, reports which are loaded, and loads or ejects them.
Everything about one runtime (ports, commands, endpoints) stays inside its class, so the
Engine page, the roles and engine.json never depend on it. LM Studio is the only backend
for now. A built-in llama.cpp backend can sit behind the same methods later.
"""

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class BackendError(Exception):
    """The backend couldn't do what was asked. The message is shown to the user."""


class BackendTimeout(BackendError):
    """The backend didn't answer in time. The operation may still finish."""


def _number(value):
    return value if type(value) is int and value > 0 else None


def _text(value):
    return value if isinstance(value, str) and value else None


def _flag(value):
    """True or False as reported. None when it isn't reported: unknown, which is not the same as no."""
    return value if isinstance(value, bool) else None


class LMStudioBackend:
    """LM Studio's local server: /api/v1 for models and load/unload, /api/v0 for load state."""

    id = "lmstudio"
    name = "LM Studio"

    def __init__(self, host="127.0.0.1", port=1234):
        self.host, self.port = host, port
        self.base_url = f"http://{host}:{port}"
        self.chat_url = self.base_url + "/v1/chat/completions"
        # Shown when the server couldn't be started automatically.
        self.start_help = f"Open LM Studio, go to Local Server, and start it on port {port}."
        # Replaced in tests, so waiting takes no real time.
        self.sleep, self.clock = time.sleep, time.monotonic

    # ---- HTTP -------------------------------------------------------------------------------
    def _request(self, path, data=None, timeout=6):
        """GET (data None) or POST JSON to LM Studio, with errors as BackendError."""
        request = Request(self.base_url + path,
                          data=json.dumps(data).encode("utf-8") if data is not None else None,
                          headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=timeout) as response:
                return json.load(response)
        except HTTPError as error:
            detail = ""
            try:
                info = json.loads(error.read(8192)).get("error")
                detail = info.get("message", "") if isinstance(info, dict) else info
            except (OSError, ValueError, AttributeError):
                pass
            note = " " + detail[:300] if isinstance(detail, str) and detail else ""
            raise BackendError(f"LM Studio couldn't manage the model (HTTP {error.code})." + note) from error
        except (OSError, ValueError) as error:
            reason = error.reason if isinstance(error, URLError) else error
            if isinstance(reason, TimeoutError):
                raise BackendTimeout("LM Studio didn't complete the model operation in time.") from error
            raise BackendError("LM Studio didn't answer. Check that its local server is running.") from error

    # ---- Reading ----------------------------------------------------------------------------
    def available(self):
        """True if the server answers now."""
        try:
            return isinstance(self._request("/v1/models", timeout=2).get("data"), list)
        except (BackendError, AttributeError):
            return False

    def _rows(self):
        response = self._request("/api/v1/models", timeout=4)
        rows = response.get("models") if isinstance(response, dict) else None
        if not isinstance(rows, list):
            raise BackendError("LM Studio didn't return its installed models.")
        return [row for row in rows if isinstance(row, dict) and _text(row.get("key"))]

    def states(self):
        """{model id: "loaded" | "loading" | "not-loaded"} from /api/v0/models.

        /api/v1 already lists a model as loaded while it's still loading, so state comes from here.
        """
        try:
            rows = self._request("/api/v0/models", timeout=3)["data"]
            found = {row["id"]: row["state"] for row in rows}
        except (KeyError, TypeError) as error:
            raise BackendError("LM Studio's model states couldn't be read.") from error
        return {key: state for key, state in found.items() if state in ("loaded", "loading", "not-loaded")}

    def list_models(self):
        """(chat models, extra facts). Each model has only what LM Studio reports.

        Vision and tool use are True or False when LM Studio reports them, None (unknown) when it
        doesn't. state is "" when it can't be read.
        """
        rows = self._rows()
        try:
            states = self.states()
        except BackendError:
            states = {}
        models, embedding = [], 0
        for row in rows:
            if row.get("type") == "embedding":
                embedding += 1
                continue
            if row.get("type") not in ("llm", "vlm"):
                continue
            capabilities = row.get("capabilities") if isinstance(row.get("capabilities"), dict) else {}
            quantization = row.get("quantization") if isinstance(row.get("quantization"), dict) else {}
            configs = [item.get("config") for item in row.get("loaded_instances") or []
                       if isinstance(item, dict) and isinstance(item.get("config"), dict)]
            models.append({
                "id": row["key"], "name": _text(row.get("display_name")) or row["key"],
                "vision": _flag(capabilities.get("vision")),
                "tools": _flag(capabilities.get("trained_for_tool_use")),
                "size": _number(row.get("size_bytes")), "params": _text(row.get("params_string")),
                "quantization": _text(quantization.get("name")),
                "max_context": _number(row.get("max_context_length")),
                "context": next((_number(config.get("context_length")) for config in configs), None),
                "state": states.get(row["key"], ""),
            })
        return models, {"embedding_models": embedding}

    def instances(self, model_id):
        """The ids to send as "model" in chat requests, for each loaded copy of one model."""
        return [instance_id for instance_id, _ in self.loaded_instances(model_id)]

    def loaded_instances(self, model_id):
        """The id and reported context of each loaded instance, in backend order."""
        for row in self._rows():
            if row["key"] == model_id:
                instances = []
                for item in row.get("loaded_instances") or []:
                    if not isinstance(item, dict) or not _text(item.get("id")):
                        continue
                    config = item.get("config")
                    context = _number(config.get("context_length")) if isinstance(config, dict) else None
                    instances.append((item["id"], context))
                return instances
        return []

    # ---- Changing ---------------------------------------------------------------------------
    def start(self):
        """Start LM Studio's server if it isn't answering. True when it answers."""
        if self.available():
            return True
        executable = shutil.which("lms")
        if executable is None:
            name = "lms.exe" if os.name == "nt" else "lms"
            bundled = Path.home() / ".lmstudio" / "bin" / name
            if bundled.is_file():
                executable = str(bundled)
        if executable:
            try:
                subprocess.run([executable, "server", "start", "--port", str(self.port), "--bind", self.host],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=20, creationflags=NO_WINDOW)
            except (OSError, subprocess.TimeoutExpired):
                pass
            for _ in range(5):
                if self.available():
                    return True
                self.sleep(0.4)
        return False

    def wait_until_loaded(self, model_id, seconds=60):
        """Wait until /api/v0 says the model is loaded. Returns its chat id."""
        deadline = self.clock() + seconds
        while self.clock() < deadline:
            try:
                if self.states().get(model_id) == "loaded":
                    return (self.instances(model_id) or [model_id])[0]
            except BackendError:
                pass
            self.sleep(2)
        raise BackendError("LM Studio hasn't confirmed the model load. If it's still loading, wait and "
                           "retry. If it stopped without loading, restart LM Studio, then retry.")

    def load(self, model_id):
        """Load one model and return its chat id. A slow load is confirmed through /api/v0."""
        try:
            result = self._request("/api/v1/models/load", {"model": model_id}, timeout=300)
            instance = result.get("instance_id") if isinstance(result, dict) else None
        except BackendTimeout:
            instance = None
        if _text(instance):
            return instance
        return self.wait_until_loaded(model_id)

    def eject(self, model_id):
        """Unload every loaded copy of one model. Returns how many were unloaded."""
        instances = self.instances(model_id)
        for instance in instances:
            self._request("/api/v1/models/unload", {"instance_id": instance}, timeout=45)
        return len(instances)
