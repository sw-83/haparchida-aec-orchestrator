---
name: orchestrator-monitor
description: Monitor a haparchida project with the inspector (CLI or the haparchida-inspector MCP server), show the user the open questions they must decide, record their answers in the decision log, and run converters only after the user confirms.
---

# Monitor the project and keep the user's decisions (`haparchida-aec-orchestrator`)

Use this skill to see where every converter stands, what waits for the user, and what the user already decided. It works on the files the converters write today; no cards or registry are needed.

## What an open question is

A point the converters cannot settle alone, so the user decides. Examples: the CDE register says "Published" but the title block says "Shared"; a file name and a title block give different revisions; an IFC round-trip difference; PDF pages that were not converted; an e-mail note linked to no container.

Each question has an ID `Q-xxxxxxxx`, the values with their sources, the possible answers (each value, the question's own options, your own value, or dismiss), and since when it has been waiting. The ID stays the same while the values stay the same; when the source changes, the old question goes and a new one opens, and decisions on the old one show as `superseded`.

**Never answer a question yourself.** Show it to the user and record only what the user says.

## Step 1: Status

```bash
haparchida-aec-orchestrator monitor --project /path/to/project
haparchida-aec-orchestrator monitor --project /path/to/project --html /path/to/project/_orchestrator/inspector.html
```

With MCP: read `haparchida://status`, or call `get_status`. `show_dashboard` opens the interactive dashboard in hosts that support MCP Apps.

## Step 2: Show what waits for the user

```bash
haparchida-aec-orchestrator questions --project /path/to/project
```

With MCP: `list_open_questions` (or `haparchida://questions`). For each question show the text, the values side by side with their sources, the possible answers and the waiting time. To check the evidence, use `list_outputs` and `read_output` (text files inside the project, bounded).

If a question has a `mail_background` (dated statements from e-mails about the same drawing) or a decision has a `newer_mail` (a mail the user could not have known when deciding), show it with its date, roles and mail ID. It is information for the user, not evidence that settles the question. An "AI reading" must be checked in the mail.

## Step 3: Record the user's answer

```bash
haparchida-aec-orchestrator decide --project /path/to/project Q-1a2b3c4d --value B --note "title block is right"
haparchida-aec-orchestrator decide --project /path/to/project Q-1a2b3c4d --dismiss
```

With MCP: `record_decision` with the user's answer. The host asks the user to confirm before anything is written; a host that cannot ask gets the command to give to the user. In the dashboard, the user's "Confirm" click records the answer.

Decisions are appended to `_orchestrator/decisions.jsonl` (`haparchida.decision/1`) and never rewritten. A later answer to the same question supersedes the earlier one. Notes must not contain e-mail addresses or home paths.

## Step 4: Run a converter (only when the user asks)

With MCP: `run_converter` with the converter and inputs inside the project. The command comes from `_orchestrator/agent_settings.json`; the user confirms the exact command first. The result is a run handle `R-…`; poll `get_run`. Runs are logged in `_orchestrator/runs.jsonl`.

- pdf-markdown (AGPL-3.0-only) runs only as a separate program and only when `mcp.include_optional_pdf_markdown` is true.
- outlook-markdown is never run: it reads private mail archives. The user runs `python3 -m outlook_markdown convert` and `brief`.
- Set `mcp.hub.allow_runs` to `false` to switch runs off for a project.

## Step 5: History

Each `monitor` run and each decision adds a point to `_orchestrator/monitor_history.jsonl` when something changed. `get_history` and the dashboard's "Questions over time" chart read it.
