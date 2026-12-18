# Workflow 06: Monitor the Series and Record the User's Decisions

## Goal

Show where every converter and the hub stand, list the open questions the user has to answer, and keep the user's answers in the decision log. Works on today's converter outputs; no cards or registry needed.

## Steps

1. **Status (read-only):**
   ```bash
   haparchida-aec-orchestrator monitor --project /path/to/project
   ```
   With MCP: read `haparchida://status` or call `get_status`. In a host with MCP Apps, `show_dashboard` opens the interactive dashboard (series board, "Waiting for you", charts, decision log, runs).

2. **Offline dashboard for the browser (optional):**
   ```bash
   haparchida-aec-orchestrator monitor --project /path/to/project --html /path/to/project/_orchestrator/inspector.html
   ```
   The file is self-contained and loads nothing from the network. It is read-only and shows the `decide` command for each answer.

3. **Show the open questions to the user:**
   ```bash
   haparchida-aec-orchestrator questions --project /path/to/project
   ```
   With MCP: `list_open_questions`. For each question show what is unclear, the values side by side with their sources, the possible answers, and how long it has waited. Use `list_outputs` and `read_output` (or the resource `haparchida://series/{tool}/file/{+path}`) when the user wants to see the evidence. If the question has a `mail_background`, show it too: what dated e-mails say about the same drawing. It is information for the user, not evidence that settles the question; an "AI reading" must be checked in the mail. **Never answer a question yourself.**

4. **Record the user's answer:**
   ```bash
   haparchida-aec-orchestrator decide --project /path/to/project Q-1a2b3c4d --value B --note "title block checked"
   ```
   With MCP: `record_decision`; the host asks the user to confirm first. Answers are appended to `_orchestrator/decisions.jsonl`; a later answer supersedes an earlier one, nothing is rewritten.

5. **Run a converter again (only when the user asks):**
   With MCP: `run_converter` with inputs inside the project. The user confirms the exact command; the result is a run handle `R-…` to poll with `get_run`. The run is logged in `_orchestrator/runs.jsonl`. outlook-markdown is never run; pdf-markdown only when enabled in the project settings.

6. **Check again:**
   ```bash
   haparchida-aec-orchestrator monitor --project /path/to/project
   ```
   A decision with a `newer_mail` was made before the hub knew a mail that says something else. Show it to the user, who opens the mail and answers again with the same or another value; the note then goes away.

   Questions whose source changed show their old decisions as `superseded`. The "Questions over time" chart grows by one point when something changed.
