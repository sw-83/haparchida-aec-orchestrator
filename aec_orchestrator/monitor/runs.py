# SPDX-License-Identifier: Apache-2.0
"""Converter runs started by the inspector, only after the user confirmed.

A run is planned from `agent_kit/defaults/converter_runs.json` (fixed argument
recipes and allowed flags), with the converter command from the project's
settings (or its `HAPARCHIDA_*_CMD` environment override). Inputs must lie
inside the project; outputs go to the folders in `workspace_layout`.

Each run gets a server-minted handle `R-<12 hex>`. Its lifecycle is appended
to `_orchestrator/runs.jsonl` (`haparchida.run/1`): one `started` line, then
one `finished`, `failed` or `aborted` line. `get_run` reads the latest line for a handle.

A run lives in the process that started it (the MCP server). When that process
ends first, the run is `aborted`: the server stops its converter processes on
exit and logs them, and a `running` run whose server process is gone (or that
started longer ago than the timeout allows) is shown as `aborted` and logged
by `mark_aborted_runs`.
"""

from __future__ import annotations

import atexit
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..agent_kit import AGENT_KIT_DIR
from ..agent_tools import split_command
from .collect import Workspace, append_jsonl, read_jsonl, resolve_inside

RUN_SCHEMA = "haparchida.run/1"
RUNS_FILE = "runs.jsonl"
RUN_LOG_DIR = "runs"
RUN_TIMEOUT_SECONDS = 3600
LOG_TAIL_CHARS = 20_000
ABORT_GRACE_SECONDS = 300
RECIPES_PATH = AGENT_KIT_DIR / "defaults" / "converter_runs.json"
STOPPED_BY_EXIT = "the server stopped while the run was going; run it again"
SERVER_GONE = "the server that started it is no longer running; run it again"
TOO_OLD = "no result after the time limit; the server that started it has probably stopped; run it again"
NEVER_RUN = {"outlook-markdown": "outlook-markdown reads private mail archives; run it yourself (python3 -m outlook_markdown)."}


def load_recipes() -> dict[str, Any]:
    return json.loads(RECIPES_PATH.read_text(encoding="utf-8"))


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _setting(settings: dict[str, Any], dotted: str) -> Any:
    node: Any = settings
    for part in dotted.split("."):
        if not isinstance(node, dict):
            return None
        node = node.get(part)
    return node


def runs_allowed(ws: Workspace) -> bool:
    hub = _setting(ws.settings, "mcp.hub") or {}
    return bool(hub.get("allow_runs", True)) if isinstance(hub, dict) else True


def plan_run(
    ws: Workspace,
    tool: str,
    inputs: list[str],
    *,
    project_id: str | None = None,
    project_name: str | None = None,
) -> dict[str, Any]:
    """Build the argument list for a run, or raise ValueError with the reason."""
    if tool in NEVER_RUN:
        raise ValueError(NEVER_RUN[tool])
    recipes = load_recipes()["runs"]
    if tool not in recipes:
        raise ValueError(f"unknown converter {tool!r}; choose one of {', '.join(sorted(recipes))}")
    recipe = recipes[tool]
    if ws.settings_error:  # the file may switch runs off: do not guess
        raise ValueError(f"runs are off until the project settings are repaired: {ws.settings_error}")
    if not runs_allowed(ws):
        raise ValueError("runs are switched off in this project (mcp.hub.allow_runs is false)")
    needs = recipe.get("requires_setting")
    if needs and not _setting(ws.settings, needs):
        raise ValueError(f"{tool} is optional and not enabled in this project (set {needs} to true)")
    spec = (ws.settings.get("series") or {}).get(tool) or {}
    env_var = spec.get("env_cmd")
    raw_cmd = (os.environ.get(env_var) if env_var else None) or spec.get("cli", "")
    command = split_command(str(raw_cmd))
    if not command:
        raise ValueError(f"no command configured for {tool}")
    if shutil.which(command[0]) is None:
        raise ValueError(f"{command[0]!r} for {tool} was not found on PATH")

    if not inputs:
        raise ValueError("give at least one input file or folder inside the project")
    if len(inputs) > int(recipe.get("max_inputs", 1)):
        raise ValueError(f"{tool} takes at most {recipe.get('max_inputs', 1)} input(s) per run")
    input_paths: list[tuple[str, Path]] = []
    for rel in inputs:
        path = resolve_inside(ws.root, rel)
        if not path.exists():
            raise ValueError(f"input not found in the project: {rel}")
        input_paths.append((path.relative_to(ws.root).as_posix() or ".", path))

    out_rel = ws.output_rel(recipe["output_key"], recipe["output_key"] + "_out")
    resolve_inside(ws.root, out_rel)
    hist_rel = ws.output_rel("vectorpdf_history", "vectorpdf_history")
    # `{stem}`: one output folder per input (ifc-json writes each model to ifc_out/<model>/).
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", input_paths[0][1].stem).strip("._") or "input"
    fills = {"out": out_rel, "history": hist_rel, "stem": stem}

    args: list[str] = []
    for token in recipe["args"]:
        if token == "{input}":
            args.append(_check_input(recipe, *input_paths[0]))
        else:
            args.append(token.format(**fills))
    for rel, path in (input_paths if "input_flags" in recipe else []):
        key = "<folder>" if path.is_dir() else path.suffix.lower()
        flag = recipe["input_flags"].get(key)
        if not flag:
            raise ValueError(f"{tool} does not take {rel} (type {key})")
        args += [flag, rel]
    for name, value in (("project_id", project_id), ("project_name", project_name)):
        if value:
            flag = (recipe.get("project_flags") or {}).get(name)
            if not flag:
                raise ValueError(f"{tool} has no {name} option")
            if len(value) > 120 or any(ch in value for ch in "\n\r\x00"):
                raise ValueError(f"invalid {name}")
            args += [flag, value]
    args += [str(f) for f in spec.get("default_flags") or []]

    allowed = set(recipe.get("allowed_flags") or [])
    bad = [a for a in args if a.startswith("-") and a not in allowed]
    if bad:
        raise ValueError(f"flags not allowed for {tool}: {', '.join(bad)}")
    argv = command + args
    return {
        "tool": tool,
        "argv": argv,
        "display": " ".join(shlex.quote(a) for a in argv),
        "output_dir": out_rel,
        "inputs": [rel for rel, _ in input_paths],
    }


def _check_input(recipe: dict[str, Any], rel: str, path: Path) -> str:
    allowed = recipe.get("input_extensions") or []
    key = "<folder>" if path.is_dir() else path.suffix.lower()
    if allowed and key not in allowed:
        raise ValueError(f"input {rel} is not one of {', '.join(allowed)}")
    return rel


# --------------------------------------------------------------------------- log


def runs_path(ws: Workspace) -> Path:
    return ws.orchestrator_dir / RUNS_FILE


def _append(ws: Workspace, entry: dict[str, Any]) -> None:
    append_jsonl(runs_path(ws), [entry])


def _host_id() -> str:
    """A short hash that only says "the same computer": the log never holds the computer's name."""
    return "host-" + hashlib.sha256(socket.gethostname().encode("utf-8", "replace")).hexdigest()[:12]


def _pid_alive(pid: int) -> bool:
    """Whether a process exists on this machine. Never sends a signal on Windows (os.kill would end it)."""
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if os.name == "nt":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return False
            code = ctypes.c_ulong()
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            kernel32.CloseHandle(handle)
            return bool(ok) and code.value == 259  # STILL_ACTIVE
        except (OSError, AttributeError):
            return True  # cannot tell: leave the run as it is
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _parse_time(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def abort_reason(run: dict[str, Any], now: datetime | None = None) -> str | None:
    """Why a `running` run cannot still be running, or None."""
    if run.get("status") != "running":
        return None
    pid = run.get("server_pid")
    if isinstance(pid, int) and run.get("server_host") in {_host_id(), socket.gethostname()} and not _pid_alive(pid):
        return SERVER_GONE
    started = _parse_time(run.get("started_at"))
    limit = timedelta(seconds=RUN_TIMEOUT_SECONDS + ABORT_GRACE_SECONDS)
    if started and (now or datetime.now(timezone.utc)) - started > limit:
        return TOO_OLD
    return None


def load_runs(ws: Workspace) -> list[dict[str, Any]]:
    """Latest state per run handle, newest first. A dead `running` run is shown as `aborted`."""
    path = runs_path(ws)
    if not path.is_file():
        return []
    latest: dict[str, dict[str, Any]] = {}
    for row in read_jsonl(path):
        if row.get("schema") == RUN_SCHEMA and isinstance(row.get("run_id"), str):
            latest[row["run_id"]] = {**latest.get(row["run_id"], {}), **row}
    for run in latest.values():
        reason = abort_reason(run)
        if reason:
            run.update({"status": "aborted", "reason": reason, "abort_logged": False})
    return sorted(latest.values(), key=lambda r: (r.get("started_at") or "", r["run_id"]), reverse=True)


def mark_aborted_runs(ws: Workspace) -> list[str]:
    """Append an `aborted` line for every dead `running` run; returns their handles."""
    done = []
    for run in load_runs(ws):
        if run["status"] == "aborted" and run.get("abort_logged") is False:
            _append(ws, {"schema": RUN_SCHEMA, "run_id": run["run_id"], "status": "aborted",
                         "reason": run["reason"], "finished_at": _now()})
            done.append(run["run_id"])
    return done


def aborted_runs(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in runs if r.get("status") == "aborted"]


def get_run(ws: Workspace, run_id: str) -> dict[str, Any] | None:
    for run in load_runs(ws):
        if run["run_id"] == run_id:
            return run
    return None


def _redact(text: str, ws: Workspace) -> str:
    text = text.replace(str(ws.root), ".")
    home = str(Path.home())
    if home and home != "/":
        text = text.replace(home, "~")
    return text


def start_run(
    ws: Workspace,
    plan: dict[str, Any],
    *,
    via: str = "mcp",
    wait: bool = False,
    timeout: float = RUN_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Log `started`, run the converter in a background thread (or inline when `wait`), return the handle."""
    started = _now()
    run_id = "R-" + hashlib.sha256(f"{plan['display']}|{started}|{os.getpid()}|{id(plan)}".encode()).hexdigest()[:12]
    entry = {
        "schema": RUN_SCHEMA,
        "run_id": run_id,
        "tool": plan["tool"],
        "command": _redact(plan["display"], ws),
        "inputs": plan["inputs"],
        "output_dir": plan["output_dir"],
        "status": "running",
        "confirmed_by": "user",
        "via": via,
        "started_at": started,
        "server_pid": os.getpid(),
        "server_host": _host_id(),
        "server_started_at": SERVER_STARTED_AT,
    }
    _append(ws, entry)
    log_rel = f"{RUN_LOG_DIR}/{run_id}.log"

    def work() -> None:
        status, code, tail = "failed", None, ""
        try:
            proc = subprocess.Popen(
                plan["argv"], cwd=ws.root, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace",  # the server's own stdin carries the MCP messages
            )
        except OSError as exc:
            proc, tail = None, f"could not start: {exc}"
        if proc is not None:
            with _ACTIVE_LOCK:
                _ACTIVE[run_id] = (ws, proc)
            try:
                out, err = proc.communicate(timeout=timeout)
                code = proc.returncode
                status = "finished" if code == 0 else "failed"
                tail = (out or "") + ("\n" + err if err else "")
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                tail = f"stopped after {timeout:.0f} s"
            except Exception as exc:  # never leave a run on "running"
                proc.kill()
                status, tail = "failed", f"the output could not be read: {type(exc).__name__}: {exc}"
            finally:
                with _ACTIVE_LOCK:
                    stopped_by_exit = _ACTIVE.pop(run_id, None) is None
            if stopped_by_exit:
                return  # the exit handler has logged the run as aborted
        tail = _redact(tail[-LOG_TAIL_CHARS:], ws)
        log_path = ws.orchestrator_dir / log_rel
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(tail, encoding="utf-8")
        _append(
            ws,
            {
                "schema": RUN_SCHEMA,
                "run_id": run_id,
                "status": status,
                "exit_code": code,
                "finished_at": _now(),
                "log": f"{ws.rel(ws.orchestrator_dir)}/{log_rel}",
            },
        )

    if wait:
        work()
    else:
        threading.Thread(target=work, name=f"haparchida-run-{run_id}", daemon=True).start()
    return entry


# --------------------------------------------------------------------------- server exit

SERVER_STARTED_AT = _now()
_ACTIVE: dict[str, tuple[Workspace, subprocess.Popen]] = {}
_ACTIVE_LOCK = threading.Lock()


def stop_active_runs(reason: str = STOPPED_BY_EXIT) -> list[str]:
    """Stop the converter processes this process started and log them as `aborted` (called at exit)."""
    with _ACTIVE_LOCK:
        active = list(_ACTIVE.items())
        _ACTIVE.clear()
    stopped = []
    for run_id, (ws, proc) in active:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        _append(ws, {"schema": RUN_SCHEMA, "run_id": run_id, "status": "aborted", "reason": reason,
                     "exit_code": proc.returncode, "finished_at": _now()})
        stopped.append(run_id)
    return stopped


def install_stop_signals() -> None:
    """Turn a termination signal into a normal exit, so `stop_active_runs` runs (the host may end the server
    with SIGTERM instead of closing its input). Only the main thread may set signal handlers."""
    if threading.current_thread() is not threading.main_thread():
        return

    def _exit(signum: int, _frame: Any) -> None:
        raise SystemExit(128 + signum)

    for name in ("SIGTERM", "SIGHUP"):
        sig = getattr(signal, name, None)
        if sig is not None:
            try:
                signal.signal(sig, _exit)
            except (OSError, ValueError):
                pass


atexit.register(stop_active_runs)
