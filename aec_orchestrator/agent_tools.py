# SPDX-License-Identifier: Apache-2.0
"""LLM-neutral agent kit utilities: probe tools, scaffold projects, render MCP configs, validate kit."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shlex
import shutil
import sys
from pathlib import Path
from typing import Any

from .agent_kit import AGENT_KIT_DIR
from .agent_kit.hooks._common import detect_privacy_leaks
from .contract import card_check
from .kit_tools import CANONICAL_KIT

DEFAULT_SETTINGS_PATH = AGENT_KIT_DIR / "defaults" / "agent_settings.json"
SETTINGS_SCHEMA_PATH = AGENT_KIT_DIR / "defaults" / "settings_v1.schema.json"
PROJECT_AGENTS_MD_PATH = AGENT_KIT_DIR / "defaults" / "AGENTS.project.md"
MCP_BUNDLE_PATH = AGENT_KIT_DIR / "mcp" / "mcp_servers.default.json"
HOOKS_MANIFEST_PATH = AGENT_KIT_DIR / "hooks" / "hooks.json"

REQUIRED_SERIES_KEYS = frozenset(
    {"cde-json", "ifc-json", "vectorpdf-json", "pdf-markdown", "aec-orchestrator"}
)
VENDOR_LOCKIN_MARKERS = (
    "~/.gemini",
    "~/.claude",
    ".agent/hooks.json",
    "subagent: true",
)

_FRONTMATTER_RE = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)


def load_default_settings() -> dict[str, Any]:
    return json.loads(DEFAULT_SETTINGS_PATH.read_text(encoding="utf-8"))


def load_settings_schema() -> dict[str, Any]:
    return json.loads(SETTINGS_SCHEMA_PATH.read_text(encoding="utf-8"))


def load_mcp_bundle() -> dict[str, Any]:
    return json.loads(MCP_BUNDLE_PATH.read_text(encoding="utf-8"))


def load_hooks_manifest() -> dict[str, Any]:
    return json.loads(HOOKS_MANIFEST_PATH.read_text(encoding="utf-8"))


def _parse_frontmatter_keys(md_text: str) -> dict[str, str]:
    match = _FRONTMATTER_RE.match(md_text)
    if not match:
        return {}
    result: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if not line.strip() or line.startswith((" ", "\t", "-")):
            continue
        if ":" in line:
            key, _, val = line.partition(":")
            result[key.strip()] = val.strip().strip("\"'")
    return result


def validate_settings_dict(data: Any, *, kit_root: Path = AGENT_KIT_DIR) -> list[str]:
    """Validate an agent_settings.json dictionary against schema + semantic rules."""
    problems = card_check.validate_schema(data, load_settings_schema())
    if problems or not isinstance(data, dict):
        return problems

    series = data.get("series", {})
    missing_series = sorted(REQUIRED_SERIES_KEYS - set(series))
    if missing_series:
        problems.append(f"series: missing required tool entries: {', '.join(missing_series)}")

    for section in ("agents", "skills", "workflows"):
        for rel in data.get(section, []):
            target = kit_root / rel
            if not target.is_file():
                problems.append(f"{section}: referenced file not found in agent_kit: {rel}")

    hooks_rel = data.get("hooks", {}).get("manifest", "")
    if hooks_rel and not (kit_root / hooks_rel).is_file():
        problems.append(f"hooks.manifest not found in agent_kit: {hooks_rel}")

    mcp_rel = data.get("mcp", {}).get("bundle", "")
    if mcp_rel and not (kit_root / mcp_rel).is_file():
        problems.append(f"mcp.bundle not found in agent_kit: {mcp_rel}")

    serialized = json.dumps(data, sort_keys=True)
    for leak in detect_privacy_leaks(serialized):
        problems.append(f"settings privacy check: {leak}")

    return problems


def validate_settings_file(path: Path, *, kit_root: Path = AGENT_KIT_DIR) -> list[str]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"could not read JSON: {exc}"]
    return validate_settings_dict(data, kit_root=kit_root)


def validate_agent_kit(kit_root: Path = AGENT_KIT_DIR) -> list[str]:
    """Validate the full bundled LLM-neutral agent kit for schema, portability, and frontmatter."""
    problems: list[str] = []
    settings_path = kit_root / "defaults" / "agent_settings.json"
    problems.extend(f"defaults/agent_settings.json: {p}" for p in validate_settings_file(settings_path, kit_root=kit_root))

    # Validate hooks manifest
    hooks_path = kit_root / "hooks" / "hooks.json"
    try:
        hooks_data = json.loads(hooks_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        problems.append(f"hooks/hooks.json: {exc}")
    else:
        if hooks_data.get("schema") != "haparchida.hooks/1":
            problems.append("hooks/hooks.json: schema must be 'haparchida.hooks/1'")
        seen_events = set()
        for entry in hooks_data.get("hooks", []):
            ev = entry.get("event")
            mod = entry.get("module", "")
            seen_events.add(ev)
            mod_file = kit_root / "hooks" / (mod.rsplit(".", 1)[-1] + ".py")
            if not mod_file.is_file():
                problems.append(f"hooks/hooks.json: hook module file missing: {mod_file.name}")
        for required_ev in ("session_start", "pre_action", "post_action", "session_stop"):
            if required_ev not in seen_events:
                problems.append(f"hooks/hooks.json: missing required lifecycle event {required_ev!r}")

    # Validate MCP bundle
    mcp_path = kit_root / "mcp" / "mcp_servers.default.json"
    try:
        mcp_data = json.loads(mcp_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        problems.append(f"mcp/mcp_servers.default.json: {exc}")
    else:
        if mcp_data.get("schema") != "haparchida.mcp_bundle/1":
            problems.append("mcp/mcp_servers.default.json: schema must be 'haparchida.mcp_bundle/1'")
        servers = mcp_data.get("servers", {})
        for req_server in ("haparchida-cde-json", "haparchida-vectorpdf-json", "haparchida-pdf-markdown", "haparchida-aec-orchestrator"):
            if req_server not in servers:
                problems.append(f"mcp/mcp_servers.default.json: missing server template {req_server!r}")
        pdf_srv = servers.get("haparchida-pdf-markdown", {})
        if pdf_srv.get("enabled") is not False:
            problems.append("mcp/mcp_servers.default.json: optional AGPL haparchida-pdf-markdown must be disabled by default")
        hub_srv = servers.get("haparchida-aec-orchestrator", {})
        for tool in hub_srv.get("confirmed_tools", []):
            if tool not in set(hub_srv.get("tools", [])) | set(hub_srv.get("app_only_tools", [])):
                problems.append(f"mcp/mcp_servers.default.json: hub confirmed tool {tool!r} is not listed")

    problems.extend(validate_inspector_parts(kit_root))

    # Validate agent frontmatter
    for agent_md in sorted((kit_root / "agents").glob("*.md")):
        fm = _parse_frontmatter_keys(agent_md.read_text(encoding="utf-8"))
        for req in ("name", "role", "version", "scope", "license_boundary"):
            if not fm.get(req):
                problems.append(f"agents/{agent_md.name}: missing frontmatter key {req!r}")

    # Validate skill frontmatter (Open Agent Skills format)
    for skill_md in sorted((kit_root / "skills").glob("*/SKILL.md")):
        fm = _parse_frontmatter_keys(skill_md.read_text(encoding="utf-8"))
        for req in ("name", "description"):
            if not fm.get(req):
                problems.append(f"skills/{skill_md.parent.name}/SKILL.md: missing frontmatter key {req!r}")
        if fm.get("name") and fm["name"] != skill_md.parent.name:
            problems.append(f"skills/{skill_md.parent.name}/SKILL.md: name {fm['name']!r} != directory name")

    # Portability & neutrality scan across all text files in agent_kit
    for path in sorted(kit_root.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        rel = path.relative_to(kit_root).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        # Allow synthetic placeholder `/Users/username/` inside hook self-tests only
        sanitized = text.replace("/Users/username/", "/path/to/user/")
        for leak in detect_privacy_leaks(sanitized):
            problems.append(f"{rel}: {leak}")
        if path.suffix in {".md", ".json"}:
            for marker in VENDOR_LOCKIN_MARKERS:
                if marker in text:
                    problems.append(f"{rel}: contains vendor-specific lock-in marker {marker!r}")

    return problems


_URL_RE = re.compile(r"\b(?:https?|wss?|ftp)://[^\s\"'<>)]+")
_SVG_NAMESPACE = "http://www.w3.org/2000/svg"


def validate_inspector_parts(kit_root: Path = AGENT_KIT_DIR) -> list[str]:
    """Check the inspector's run recipes and its offline dashboard page."""
    problems: list[str] = []
    recipes_path = kit_root / "defaults" / "converter_runs.json"
    try:
        recipes = json.loads(recipes_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"defaults/converter_runs.json: {exc}"]
    if recipes.get("schema") != "haparchida.converter_runs/1":
        problems.append("defaults/converter_runs.json: schema must be 'haparchida.converter_runs/1'")
    settings = load_default_settings() if kit_root == AGENT_KIT_DIR else json.loads(
        (kit_root / "defaults" / "agent_settings.json").read_text(encoding="utf-8")
    )
    outputs = settings.get("workspace_layout", {}).get("outputs", {})
    for tool, recipe in recipes.get("runs", {}).items():
        spec = settings.get("series", {}).get(tool)
        if spec is None:
            problems.append(f"defaults/converter_runs.json: {tool!r} is not a series tool")
            continue
        if spec.get("invocation") == "manual":
            problems.append(f"defaults/converter_runs.json: {tool!r} is run by the user and must not have a recipe")
        if recipe.get("output_key") not in outputs:
            problems.append(f"defaults/converter_runs.json: {tool!r} output_key is not in workspace_layout.outputs")
        allowed = set(recipe.get("allowed_flags", []))
        used = [a for a in recipe.get("args", []) if a.startswith("-")]
        used += list(recipe.get("input_flags", {}).values()) + list(recipe.get("project_flags", {}).values())
        used += [f for f in spec.get("default_flags", []) if str(f).startswith("-")]
        for flag in used:
            if flag not in allowed:
                problems.append(f"defaults/converter_runs.json: {tool!r} uses {flag!r}, which is not in allowed_flags")
    page = kit_root.parent / "monitor" / "dashboard.html"
    if not page.is_file():
        problems.append("monitor/dashboard.html: missing")
    else:
        for url in _URL_RE.findall(page.read_text(encoding="utf-8")):
            if url != _SVG_NAMESPACE:
                problems.append(f"monitor/dashboard.html: external URL {url!r} (the page must work offline)")
    return problems


def split_command(raw_cmd: str) -> list[str]:
    """Split a command line from the settings or an environment variable.

    On Windows the split keeps backslashes (`D:\\exports\\tools\\cde-json.exe`) and removes the quotes around a path with
    spaces; elsewhere it follows POSIX shell rules.
    """
    if not raw_cmd:
        return []
    try:
        if os.name != "nt":
            return shlex.split(raw_cmd)
        parts = shlex.split(raw_cmd, posix=False)
    except ValueError:  # unbalanced quotes in a hand-set environment variable
        return raw_cmd.split()
    return [part[1:-1] if len(part) >= 2 and part[0] == part[-1] == '"' else part for part in parts]


def probe_series_tools(settings: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    """Check which haparchida series CLIs are available in the current environment."""
    cfg = settings if settings is not None else load_default_settings()
    out: dict[str, dict[str, Any]] = {}
    for key, spec in cfg.get("series", {}).items():
        env_var = spec.get("env_cmd", "")
        raw_cmd = (os.environ.get(env_var) if env_var else None) or spec.get("cli", "")
        manual = spec.get("invocation") == "manual"
        parts = [] if manual else split_command(raw_cmd)
        available = False
        resolved: str | None = None

        if manual:
            pass  # run by the user outside any shell (for example an Outlook macro); nothing to probe
        elif key == "aec-orchestrator":
            available = True
            resolved = shutil.which(parts[0]) if parts else sys.executable
            if not resolved:
                resolved = f"{sys.executable} -m aec_orchestrator"
        elif key == "pdf-markdown":
            if os.environ.get(env_var) and parts:
                resolved = shutil.which(parts[0])
                available = resolved is not None
            elif importlib.util.find_spec("pdf_markdown") is not None:
                available = True
                resolved = f"{sys.executable} -m pdf_markdown"
        elif parts:
            resolved = shutil.which(parts[0])
            available = resolved is not None

        out[key] = {
            "repo": spec.get("repo"),
            "cli": raw_cmd,
            "env_cmd": env_var,
            "license": spec.get("license"),
            "optional_external": bool(spec.get("optional_external", False)),
            "available": available,
            "manual": manual,
            "resolved": resolved,
            "mcp_supported": bool(spec.get("mcp", {}).get("supported", False)),
        }
    return out


def render_mcp_config(
    project_dir: Path | str,
    *,
    include_pdf_markdown: bool = False,
    include_planned: bool = False,
    python_executable: str = "python3",
) -> dict[str, Any]:
    """Render standard vendor-neutral `{\"mcpServers\": {...}}` JSON for a project directory."""
    proj_str = str(Path(project_dir))
    bundle = load_mcp_bundle()
    mcp_servers: dict[str, Any] = {}

    for name, spec in bundle.get("servers", {}).items():
        status = spec.get("status", "")
        enabled = bool(spec.get("enabled", False))
        if name == "haparchida-pdf-markdown":
            if not include_pdf_markdown:
                continue
        elif status.startswith("planned"):
            if not include_planned:
                continue
        elif not enabled:
            continue

        cmd = str(spec["command"]).replace("${PYTHON}", python_executable).replace("${PROJECT_DIR}", proj_str)
        args = [
            str(a).replace("${PYTHON}", python_executable).replace("${PROJECT_DIR}", proj_str)
            for a in spec.get("args", [])
        ]
        entry: dict[str, Any] = {"command": cmd, "args": args}
        if spec.get("env"):
            entry["env"] = dict(spec["env"])
        mcp_servers[name] = entry

    return {"mcpServers": mcp_servers}


def init_project_agent_workspace(
    project_dir: Path | str,
    *,
    include_pdf_markdown: bool = False,
    force: bool = False,
) -> list[str]:
    """Scaffold neutral `_orchestrator/agent_settings.json`, `_orchestrator/mcp.json`, and `AGENTS.md`."""
    root = Path(project_dir)
    orch = root / "_orchestrator"
    orch.mkdir(parents=True, exist_ok=True)

    settings = load_default_settings()
    if include_pdf_markdown:
        settings["mcp"]["include_optional_pdf_markdown"] = True

    targets = [
        (orch / "agent_settings.json", json.dumps(settings, indent=2, ensure_ascii=False) + "\n"),
        (
            orch / "mcp.json",
            json.dumps(
                render_mcp_config(".", include_pdf_markdown=include_pdf_markdown),
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
        ),
        (root / "AGENTS.md", PROJECT_AGENTS_MD_PATH.read_text(encoding="utf-8")),
    ]

    for dst, _ in targets:
        if dst.exists() and not force:
            raise ValueError(f"target already exists (use --force to overwrite): {dst}")

    written: list[str] = []
    for dst, content in targets:
        dst.write_text(content, encoding="utf-8")
        written.append(dst.relative_to(root).as_posix())
    return written


def collect_agent_status(project_dir: Path | None = None) -> dict[str, Any]:
    """Collect neutral status across canonical kit, agent kit, series CLIs, and optional project."""
    settings = load_default_settings()
    kit_problems = card_check.verify_kit(CANONICAL_KIT)
    agent_kit_problems = validate_agent_kit()
    tools = probe_series_tools(settings)

    project_status: dict[str, Any] | None = None
    if project_dir is not None:
        proj = Path(project_dir)
        orch = proj / "_orchestrator"
        settings_file = orch / "agent_settings.json"
        project_status = {
            "exists": proj.is_dir(),
            "initialized": settings_file.is_file(),
            "has_agents_md": (proj / "AGENTS.md").is_file(),
            "has_mcp_json": (orch / "mcp.json").is_file(),
            "card_count": sum(1 for _ in proj.rglob("*.card.json")) if proj.is_dir() else 0,
            "settings_problems": validate_settings_file(settings_file) if settings_file.is_file() else [],
        }

    return {
        "schema": "haparchida.agent_status/1",
        "kit_version": settings["kit_version"],
        "canonical_kit_ok": not kit_problems,
        "canonical_kit_hash": card_check.kit_hash(CANONICAL_KIT),
        "agent_kit_ok": not agent_kit_problems,
        "agent_kit_problems": agent_kit_problems,
        "counts": {
            "agents": len(settings["agents"]),
            "skills": len(settings["skills"]),
            "workflows": len(settings["workflows"]),
            "hooks": len(load_hooks_manifest().get("hooks", [])),
            "mcp_servers": len(load_mcp_bundle().get("servers", {})),
        },
        "series": tools,
        "project": project_status,
    }
