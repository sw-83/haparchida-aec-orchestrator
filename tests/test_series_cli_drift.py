# SPDX-License-Identifier: Apache-2.0
"""Every command the agent kit tells an agent to run must exist.

Converter commands are checked against `tests/data/series_cli.json`, a snapshot of the subcommands and flags of the
published converters (taken from their `--help`). Orchestrator commands are checked against the real parser.
Commands of later roadmap phases (`sync`) are skipped.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import unittest
from pathlib import Path

from aec_orchestrator.agent_kit import AGENT_KIT_DIR
from aec_orchestrator.cli import build_parser

REPO_ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = json.loads((REPO_ROOT / "tests" / "data" / "series_cli.json").read_text(encoding="utf-8"))
TOOLS = {
    "python3 -m pdf_markdown": "pdf-markdown",
    "python3 -m outlook_markdown": "outlook-markdown",
    "cde-json": "cde-json",
    "ifc-json": "ifc-json",
    "vectorpdf-json": "vectorpdf-json",
    "haparchida-aec-orchestrator": "hub",
}
PLANNED_HUB_COMMANDS: set[str] = set()


def documented_commands() -> list[tuple[str, str, str]]:
    """(file, tool, arguments) for every command in code blocks and inline code of the kit and AGENTS.md."""
    found = []
    files = sorted(AGENT_KIT_DIR.rglob("*.md")) + [REPO_ROOT / "AGENTS.md"]
    for path in files:
        text = re.sub(r"\\\n\s*", " ", path.read_text(encoding="utf-8"))
        candidates = []
        for block in re.findall(r"```[a-z]*\n(.*?)```", text, re.S):
            candidates += block.splitlines()
        candidates += re.findall(r"`([^`\n]+)`", text)
        for cand in candidates:
            cand = cand.strip()
            for prefix in sorted(TOOLS, key=len, reverse=True):
                if cand == prefix or cand.startswith(prefix + " "):
                    found.append((path.name, TOOLS[prefix], cand[len(prefix):].strip()))
                    break
    return found


def tokens(args: str) -> list[str]:
    args = re.sub(r"<[^>]*>", "VALUE", args).replace("[", " ").replace("]", " ")
    try:
        return shlex.split(args)
    except ValueError:
        return args.split()


def is_flag(tok: str) -> bool:
    return tok.startswith("-") and not re.fullmatch(r"-?\d+(\.\d+)?", tok)


def converter_problems(tool: str, args: str) -> list[str]:
    spec = SNAPSHOT[tool]
    toks = tokens(args)
    if spec["subcommands"] and toks and not is_flag(toks[0]):
        if toks[0] not in spec["subcommands"]:
            return [f"unknown subcommand {toks[0]!r} (published: {', '.join(spec['subcommands'])})"]
        allowed, rest = set(spec["subcommands"][toks[0]]), toks[1:]
    else:
        allowed, rest = set(spec["flags"]), toks
    return [f"unknown flag {t.split('=')[0]!r}" for t in rest if is_flag(t) and t.split("=")[0] not in allowed]


def _subparsers(parser: argparse.ArgumentParser):
    return next((a for a in parser._actions if isinstance(a, argparse._SubParsersAction)), None)


def hub_problems(args: str) -> list[str]:
    toks = tokens(args)
    if toks and toks[0] in PLANNED_HUB_COMMANDS:
        return []
    parser = build_parser()
    i = 0
    while i < len(toks) and not is_flag(toks[i]):
        sub = _subparsers(parser)
        if sub is None:
            break
        if toks[i] == "VALUE":
            return []  # placeholder for a choice, such as `agent hook <event>`
        if toks[i] not in sub.choices:
            return [f"unknown subcommand {toks[i]!r}"]
        parser = sub.choices[toks[i]]
        i += 1
    allowed = {opt for action in parser._actions for opt in action.option_strings}
    return [f"unknown flag {t.split('=')[0]!r}" for t in toks[i:] if is_flag(t) and t.split("=")[0] not in allowed]


class SeriesCliDriftTest(unittest.TestCase):
    def test_snapshot_covers_the_published_converters(self) -> None:
        for tool in ("cde-json", "ifc-json", "vectorpdf-json", "pdf-markdown", "outlook-markdown"):
            self.assertIn(tool, SNAPSHOT)
        self.assertIn("convert", SNAPSHOT["pdf-markdown"]["subcommands"])
        self.assertIn("--params", SNAPSHOT["ifc-json"]["flags"])

    def test_kit_finds_commands_to_check(self) -> None:
        tools = {tool for _, tool, _ in documented_commands()}
        self.assertTrue({"cde-json", "ifc-json", "vectorpdf-json", "pdf-markdown", "outlook-markdown", "hub"} <= tools, tools)

    def test_every_documented_command_exists(self) -> None:
        problems = []
        for fname, tool, args in documented_commands():
            found = hub_problems(args) if tool == "hub" else converter_problems(tool, args)
            problems += [f"{fname}: `{tool} {args}`: {p}" for p in found]
        self.assertEqual(problems, [], "\n".join(problems))

    def test_the_old_pdf_markdown_call_would_be_caught(self) -> None:
        self.assertTrue(converter_problems("pdf-markdown", "/path/to/docs/ -o /path/to/out"))
        self.assertFalse(converter_problems("pdf-markdown", "convert /path/to/docs/ -o /path/to/out"))

    def test_inspector_run_recipes_use_published_flags(self) -> None:
        recipes = json.loads((AGENT_KIT_DIR / "defaults" / "converter_runs.json").read_text(encoding="utf-8"))["runs"]
        problems = []
        for tool, recipe in recipes.items():
            spec = SNAPSHOT[tool]
            first = recipe["args"][0]
            if spec["subcommands"]:
                self.assertIn(first, spec["subcommands"], tool)
                published = set(spec["subcommands"][first])
            else:
                published = set(spec["flags"])
            problems += [f"{tool}: {flag}" for flag in recipe["allowed_flags"] if flag not in published]
        self.assertEqual(problems, [], "\n".join(problems))

    def test_options_only_named_in_help_prose_are_not_top_level_flags(self) -> None:
        # pdf-markdown's top-level help says "--lookup is the only option that goes online"; --lookup belongs to convert
        self.assertTrue(converter_problems("pdf-markdown", "--lookup crossref /path/to/docs/"))
        self.assertFalse(converter_problems("pdf-markdown", "convert /path/to/docs/ --lookup crossref"))


if __name__ == "__main__":
    unittest.main()
