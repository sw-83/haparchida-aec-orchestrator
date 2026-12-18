# SPDX-License-Identifier: Apache-2.0
"""haparchida inspector: a local MCP server over one project workspace (stdio).

Needs the optional extra `mcp` (`mcp>=2.3,<3`, MCP spec 2026-07-28):

- **resources** (the converted files as context): `haparchida://status`,
  `haparchida://questions`, `haparchida://decisions`, and the templates
  `haparchida://series/{tool}/summary` and `haparchida://series/{tool}/file/{+path}`;
- **tools**: status, open questions, decisions, outputs, history (read-only);
  `record_decision` and `run_converter` (only after you confirm);
- **prompts**: one per converter skill, plus the monitor and the coordinator;
- **MCP App** (`io.modelcontextprotocol/ui`): `show_dashboard` opens
  `ui://haparchida/dashboard.html`.

Confirmation: `record_decision` and `run_converter` ask you through the
host (an `input_required` round, MCP 2026-07-28). A host that cannot ask gets
a refusal with the command to run yourself. In the dashboard, your click on
"Confirm" is the confirmation (app-only tool `dashboard_record_decision`).

Runs use the server-minted handle `R-…` (the SDK has no Tasks extension yet);
read their state with `get_run`.
"""

# No `from __future__ import annotations`: the SDK evaluates the Resolve(...) annotations
# of the tools below at runtime, and they name functions local to build_server().

import json
import re
from pathlib import Path
from typing import Annotated, Any

from mcp.server.apps import Apps, client_supports_apps
from mcp.server.elicitation import AcceptedElicitation, ElicitationResult
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ResourceError, ToolError
from mcp.server.mcpserver.resolve import Elicit, Resolve
from mcp_types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field

from . import __version__
from .agent_kit import AGENT_KIT_DIR
from .mcp_contract import AecQueryContract
from .monitor import Workspace, build_snapshot, record_decision as _record_decision, record_history
from .monitor.collect import SERIES_ORDER, resolve_inside
from .monitor.dashboard import APP_RESOURCE_URI, render_app
from .monitor.questions import decide_command, find_question
from .monitor.runs import get_run as _get_run
from .monitor.runs import install_stop_signals, load_runs, mark_aborted_runs, plan_run, start_run
from .sync.registry import load_registry

SERVER_NAME = "haparchida-inspector"
MAIL_NOTE = " `mail_background` and `newer_mail` show what e-mails say: information for the user, not evidence that settles a question."
READ_MAX_BYTES = 256 * 1024
READ_DEFAULT_BYTES = 64 * 1024
TEXT_SUFFIXES = {".json", ".jsonl", ".md", ".csv", ".txt", ".log", ".ifc", ".yaml", ".yml", ".tsv"}
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
WRITES_LOG = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
RUNS_TOOL = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)

PROMPT_SKILLS = (
    "aec-project-intake",
    "cde-register-conversion",
    "ifc-model-conversion",
    "vectorpdf-drawing-conversion",
    "pdf-document-conversion",
    "orchestrator-reconcile",
    "orchestrator-monitor",
)
_FRONTMATTER_RE = re.compile(r"\A---\r?\n.*?\r?\n---\r?\n", re.S)


# --------------------------------------------------------------------------- result models


class Open(BaseModel):
    """Free-form JSON object (the haparchida.* schemas are documented in the repository)."""

    model_config = ConfigDict(extra="allow")


class StatusResult(Open):
    workspace: str
    generated_at: str
    question_counts: dict[str, int]


class QuestionsResult(Open):
    count: int
    questions: list[dict[str, Any]]


class DecisionsResult(Open):
    count: int
    decisions: list[dict[str, Any]]


class OutputsResult(Open):
    tool: str
    output_dir: str
    files: list[str]


class ReadResult(Open):
    path: str
    size: int
    truncated: bool
    text: str


class HistoryResult(Open):
    points: list[dict[str, Any]]


class DecisionResult(Open):
    recorded: bool
    message: str
    decision: dict[str, Any] | None = None
    command: str | None = None


class RunResult(Open):
    started: bool
    message: str
    run: dict[str, Any] | None = None
    command: str | None = None


class RunsResult(Open):
    runs: list[dict[str, Any]]


class EntityResult(Open):
    found: bool
    message: str
    entity: dict[str, Any] | None = None


class EntitiesResult(Open):
    count: int
    entities: list[dict[str, Any]]


class TraceResult(Open):
    count: int
    matches: list[dict[str, Any]]


class ClaimsResult(Open):
    entity: str
    key: str | None = None
    resolved: dict[str, Any]
    claims: list[dict[str, Any]]


class IssuesResult(Open):
    count: int
    issues: list[dict[str, Any]]


class ValidationsResult(Open):
    count: int
    validations: list[dict[str, Any]]


class DecisionGraphResult(Open):
    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]]


class SearchClaimsResult(Open):
    count: int
    claims: list[dict[str, Any]]


class Confirm(BaseModel):
    confirm: bool = Field(description="Yes, go ahead")


# --------------------------------------------------------------------------- helpers


def _can_ask(ctx: Context) -> bool:
    caps = ctx.client_capabilities
    return bool(caps is not None and getattr(caps, "elicitation", None))


def _skill_text(name: str) -> str:
    path = AGENT_KIT_DIR / "skills" / name / "SKILL.md"
    return _FRONTMATTER_RE.sub("", path.read_text(encoding="utf-8"), count=1).strip()


def _tile(snapshot: dict[str, Any], tool: str) -> dict[str, Any]:
    for tile in snapshot["series"]:
        if tile["tool"] == tool:
            return tile
    raise ValueError(f"unknown tool {tool!r}; choose one of {', '.join(SERIES_ORDER)}")


def _public_tiles(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    return [{k: v for k, v in t.items() if k != "files"} for t in snapshot["series"]]


def _brief(snapshot: dict[str, Any]) -> str:
    qc = snapshot["question_counts"]
    parts = [f"{t['tool']}: {t['state']}" for t in snapshot["series"]]
    return f"{qc['open']} open question(s); " + "; ".join(parts)


# --------------------------------------------------------------------------- server


def build_server(project: Path | str) -> MCPServer:
    """Build the inspector for one project folder. Tool order is the registration order below."""
    root = Path(project).resolve()
    Workspace.open(root)  # fail early on a missing folder
    contract = AecQueryContract(root)

    def ws() -> Workspace:
        return Workspace.open(root)

    def snapshot() -> dict[str, Any]:
        return build_snapshot(ws())

    apps = Apps()
    apps.add_html_resource(APP_RESOURCE_URI, render_app(), title="haparchida inspector dashboard")

    # App tools must be registered before MCPServer(extensions=[apps]) is built.
    @apps.tool(
        resource_uri=APP_RESOURCE_URI,
        name="show_dashboard",
        title="Show the inspector dashboard",
        description=(
            "Open the interactive inspector dashboard: series status, the open questions waiting for the "
            "user (with answer buttons), the decision log, converter runs, and status and history charts. "
            "Returns the full haparchida.monitor/1 snapshot."
        ),
        annotations=READ_ONLY,
    )
    def show_dashboard(ctx: Context) -> StatusResult:
        snap = snapshot()
        return StatusResult(**snap, app=client_supports_apps(ctx))

    @apps.tool(
        resource_uri=APP_RESOURCE_URI,
        visibility=["app"],
        name="dashboard_record_decision",
        title="Record a decision from the dashboard",
        description="Used by the dashboard only: the user's Confirm click records the answer.",
        annotations=WRITES_LOG,
    )
    def dashboard_record_decision(
        ctx: Context,
        question_id: str,
        value: str | None = None,
        dismiss: bool = False,
        note: str = "",
        actor_role: str | None = None,
        rationale_code: str | None = None,
    ) -> DecisionResult:
        if not client_supports_apps(ctx):
            return DecisionResult(
                recorded=False,
                message="This tool is for the dashboard only; use record_decision.",
                command=decide_command(question_id),
            )
        return _decide(question_id, value, dismiss, note, via="mcp-app", actor_role=actor_role, rationale_code=rationale_code)

    mcp = MCPServer(
        SERVER_NAME,
        instructions=(
            "Local inspector for one haparchida project. Read haparchida://status first. Open questions are "
            "the user's to decide: show them, never answer them yourself. record_decision and run_converter "
            "ask the user to confirm. Never invent converter commands. After the user runs 'sync', the "
            "registry tools (get_entity, find_entities, trace_artifact, get_claims, query_issues, "
            "query_validations, get_decision_graph, search_claims) show the reconciled project."
        ),
        version=__version__,
        extensions=[apps],
    )

    def _decide(
        question_id: str,
        value: str | None,
        dismiss: bool,
        note: str,
        *,
        via: str,
        actor_role: str | None = None,
        rationale_code: str | None = None,
    ) -> DecisionResult:
        w = ws()
        snap = build_snapshot(w)
        question = find_question(snap["questions"], question_id)
        if question is None:
            return DecisionResult(recorded=False, message=f"No current question {question_id}.")
        try:
            entry, appended = _record_decision(
                w,
                question,
                value=value,
                dismiss=dismiss,
                note=note,
                via=via,
                actor_role=actor_role,
                rationale_code=rationale_code,
            )
        except ValueError as exc:
            return DecisionResult(recorded=False, message=str(exc))
        after = build_snapshot(w)
        record_history(w, after)
        return DecisionResult(
            recorded=appended,
            message="recorded" if appended else "already recorded",
            decision=entry,
            snapshot=after,
        )

    # ------------------------------------------------------------------ read-only tools

    @mcp.tool(title="Project status", description="Status of every converter and the hub, and question counts.", annotations=READ_ONLY)
    def get_status() -> StatusResult:
        snap = snapshot()
        return StatusResult(
            workspace=snap["workspace"],
            generated_at=snap["generated_at"],
            question_counts=snap["question_counts"],
            hub={k: v for k, v in snap["hub"].items() if k != "runs"},
            series=_public_tiles(snap),
            summary=_brief(snap),
        )

    @mcp.tool(
        title="Open questions",
        description=(
            "The questions waiting for the user's decision, oldest and most severe first. Each has the "
            "conflicting values with sources and the possible answers. Do not answer them yourself." + MAIL_NOTE
        ),
        annotations=READ_ONLY,
    )
    def list_open_questions(tool: str | None = None, include_answered: bool = False) -> QuestionsResult:
        qs = [
            q
            for q in snapshot()["questions"]
            if (include_answered or q["state"] == "open") and (tool is None or q["tool"] == tool)
        ]
        return QuestionsResult(count=len(qs), questions=qs)

    @mcp.tool(title="One question", description="One question by its ID (Q-xxxxxxxx)." + MAIL_NOTE, annotations=READ_ONLY)
    def get_question(question_id: str) -> QuestionsResult:
        q = find_question(snapshot()["questions"], question_id)
        return QuestionsResult(count=1 if q else 0, questions=[q] if q else [])

    @mcp.tool(title="Decision log", description="The user's decisions, newest first." + MAIL_NOTE, annotations=READ_ONLY)
    def list_decisions(limit: int = 50) -> DecisionsResult:
        ds = snapshot()["decisions"][: max(1, min(limit, 200))]
        return DecisionsResult(count=len(ds), decisions=ds)

    @mcp.tool(title="Converter outputs", description="Files a converter wrote in this project.", annotations=READ_ONLY)
    def list_outputs(tool: str) -> OutputsResult:
        try:
            tile = _tile(snapshot(), tool)
        except ValueError as exc:
            raise ToolError(str(exc)) from None
        return OutputsResult(tool=tool, output_dir=tile["output_dir"], files=tile["files"])

    @mcp.tool(
        title="Read an output file",
        description="Read a text file inside the project (bounded; paths relative to the project folder).",
        annotations=READ_ONLY,
    )
    def read_output(path: str, max_bytes: int = READ_DEFAULT_BYTES) -> ReadResult:
        try:
            return ReadResult(**_read(path, max_bytes))
        except ValueError as exc:
            raise ToolError(str(exc)) from None

    @mcp.tool(title="Monitor history", description="Points recorded by 'monitor' runs and decisions.", annotations=READ_ONLY)
    def get_history(limit: int = 100) -> HistoryResult:
        return HistoryResult(points=snapshot()["history"][-max(1, min(limit, 500)) :])

    @mcp.tool(title="Converter runs", description="Runs started from the inspector, newest first.", annotations=READ_ONLY)
    def list_runs(limit: int = 20) -> RunsResult:
        return RunsResult(runs=load_runs(ws())[: max(1, min(limit, 100))])

    @mcp.tool(title="One run", description="State of a run by its handle (R-…), as returned by run_converter.", annotations=READ_ONLY)
    def get_run(run_id: str) -> RunResult:
        run = _get_run(ws(), run_id)
        if run is None:
            return RunResult(started=False, message=f"No run {run_id}.")
        return RunResult(started=True, message=run.get("status", "unknown"), run=run)

    # ------------------------------------------------------------------ registry (written by `sync`)

    def _registry() -> dict[str, Any]:
        reg = load_registry(ws())
        if reg is None:
            raise ToolError("No registry yet: the user runs 'haparchida-aec-orchestrator sync <project>' first.")
        return reg

    def _summary(entity: dict[str, Any]) -> dict[str, Any]:
        return {
            "key": entity["key"],
            "type": entity["type"],
            "resolved": {k: {"value": v.get("value"), "state": v["state"]} for k, v in entity["resolved"].items()},
            "links": len(entity.get("links") or []),
            "open_items": entity.get("open_items") or [],
        }

    @mcp.tool(
        title="One registry entity",
        description=(
            "A container, revision, storey or space from the registry by key (for example "
            "'container:PRJ01-ARC-B1-01-GR-0101', 'storey:01', 'space:01/1.04'): resolved values with their "
            "state, linked files, revisions, open items. Claims are left out; use get_claims."
        ),
        annotations=READ_ONLY,
    )
    def get_entity(key: str) -> EntityResult:
        for entity in _registry()["entities"]:
            if entity["key"] == key:
                return EntityResult(found=True, message="ok", entity={k: v for k, v in entity.items() if k != "claims"})
        return EntityResult(found=False, message=f"No entity {key}; use find_entities.")

    @mcp.tool(
        title="Find registry entities",
        description=(
            "Search the registry. type: container, revision, storey or space. text: part of the key or of a "
            "resolved value. state: only entities with a key in this state (agreed, single_source, conflict, "
            "decided, unresolved, historical)."
        ),
        annotations=READ_ONLY,
    )
    def find_entities(type: str | None = None, text: str | None = None, state: str | None = None, limit: int = 50) -> EntitiesResult:
        needle = (text or "").strip().casefold()
        out = []
        for entity in _registry()["entities"]:
            if type and entity["type"] != type:
                continue
            if state and not any(v["state"] == state for v in entity["resolved"].values()):
                continue
            if needle:
                hay = [entity["key"]] + [str(v.get("value")) for v in entity["resolved"].values()]
                if not any(needle in h.casefold() for h in hay):
                    continue
            out.append(_summary(entity))
        out = out[: max(1, min(limit, 500))]
        return EntitiesResult(count=len(out), entities=out)

    @mcp.tool(
        title="Trace a file",
        description=(
            "Where a converted file went: its card, the container it is linked to (and by which tier), the "
            "entities that use its claims, and the open questions about it. query: a file name, a path "
            "relative to the project, or the start of its sha256 (8+ characters)."
        ),
        annotations=READ_ONLY,
    )
    def trace_artifact(query: str) -> TraceResult:
        reg = _registry()
        q = query.strip()
        qf = q.casefold()
        matches = []
        for card in reg["cards"]:
            source = card.get("source") or {}
            sha = str(source.get("sha256") or "")
            names = {str(source.get("filename") or "").casefold(), str(card.get("path") or "").casefold(),
                     str(card.get("native") or "").casefold()}
            if not (qf in names or (len(q) >= 8 and sha.startswith(qf))):
                continue
            cid = card.get("card_id")
            links = [{"entity": e["key"], **lk} for e in reg["entities"] for lk in e.get("links") or [] if lk["card_id"] == cid]
            used_by = sorted({e["key"] for e in reg["entities"] if any(c["card_id"] == cid for c in e.get("claims") or [])})
            questions = [
                {"id": qq["id"], "state": qq["state"], "title": qq["title"]}
                for qq in reg["open_questions"]
                if any(str(source.get("filename")) in str(v.get("source")) for v in qq.get("values") or [])
                or str(source.get("filename")) in str(qq.get("source"))
            ]
            matches.append({"card": card, "links": links, "used_by": used_by, "questions": questions})
        return TraceResult(count=len(matches), matches=matches)

    @mcp.tool(
        title="Claims behind an entity",
        description=(
            "Every claim the registry holds for an entity, with provenance (converter, card, source file and "
            "hash, evidence pointer, confidence). key: one claim key such as 'status' or 'space.area_m2'."
        ),
        annotations=READ_ONLY,
    )
    def get_claims(entity: str, key: str | None = None) -> ClaimsResult:
        for ent in _registry()["entities"]:
            if ent["key"] == entity:
                claims = [c for c in ent.get("claims") or [] if key is None or c["key"] == key]
                resolved = ent["resolved"] if key is None else {key: ent["resolved"].get(key)}
                return ClaimsResult(entity=entity, key=key, resolved=resolved, claims=claims)
        raise ToolError(f"No entity {entity}; use find_entities.")

    @mcp.tool(
        title="Query BCF issues",
        description="List first-class BCF issue entities from the registry, optionally filtered by status or affected container.",
        annotations=READ_ONLY,
    )
    def query_issues(status: str | None = None, container: str | None = None, limit: int = 50) -> IssuesResult:
        try:
            return IssuesResult(**contract.query_issues(status=status, container=container, limit=limit))
        except ValueError as exc:
            raise ToolError(str(exc)) from None

    @mcp.tool(
        title="Query IDS/LOIN/SHACL validations",
        description="List deterministic validation_check entities (IDS, LOIN, SHACL) with optional standard, status, or container filters.",
        annotations=READ_ONLY,
    )
    def query_validations(
        standard: str | None = None, status: str | None = None, container: str | None = None, limit: int = 50
    ) -> ValidationsResult:
        try:
            return ValidationsResult(**contract.query_validations(standard=standard, status=status, container=container, limit=limit))
        except ValueError as exc:
            raise ToolError(str(exc)) from None

    @mcp.tool(
        title="Decision provenance graph",
        description="Return _orchestrator/decision_graph.json linking questions, evidence claims, AI proposals, and human decisions.",
        annotations=READ_ONLY,
    )
    def get_decision_graph(question_id: str | None = None, entity: str | None = None) -> DecisionGraphResult:
        try:
            return DecisionGraphResult(**contract.get_decision_graph(question_id=question_id, entity=entity))
        except ValueError as exc:
            raise ToolError(str(exc)) from None

    @mcp.tool(
        title="Search claims across entities",
        description="Iterative claim search across all registry entities by claim key, value substring, producer tool, or entity type.",
        annotations=READ_ONLY,
    )
    def search_claims(
        key: str | None = None,
        value_contains: str | None = None,
        tool: str | None = None,
        entity_type: str | None = None,
        limit: int = 50,
    ) -> SearchClaimsResult:
        try:
            return SearchClaimsResult(
                **contract.search_claims(key=key, value_contains=value_contains, tool=tool, entity_type=entity_type, limit=limit)
            )
        except ValueError as exc:
            raise ToolError(str(exc)) from None

    def _read(path: str, max_bytes: int) -> dict[str, Any]:
        w = ws()
        target = resolve_inside(w.root, path)
        if not target.is_file():
            raise ValueError(f"not a file in the project: {path}")
        if target.suffix.lower() not in TEXT_SUFFIXES:
            raise ValueError(f"only text outputs can be read ({', '.join(sorted(TEXT_SUFFIXES))})")
        limit = max(1, min(int(max_bytes), READ_MAX_BYTES))
        size = target.stat().st_size
        with target.open("rb") as fh:
            raw = fh.read(limit)
        return {
            "path": target.relative_to(w.root).as_posix(),
            "size": size,
            "truncated": size > limit,
            "text": raw.decode("utf-8", errors="replace"),
        }

    # ------------------------------------------------------------------ confirmed actions

    def ask_decision(
        ctx: Context, question_id: str, value: str | None = None, dismiss: bool = False, note: str = "",
        actor_role: str | None = None, rationale_code: str | None = None,
    ) -> Any:
        q = find_question(snapshot()["questions"], question_id)
        if q is None or not _can_ask(ctx) or dismiss == (value is not None):
            return Confirm(confirm=False)
        what = "Dismiss" if dismiss else f"Record the answer “{value}” for"
        extra = [f"{label}: “{text.strip()}”" for label, text in
                 (("Note", note), ("Decided by (role)", actor_role), ("Reason code", rationale_code)) if (text or "").strip()]
        return Elicit("\n".join([f"{what} {question_id}: {q['title']}?", *extra]), Confirm)

    @mcp.tool(
        title="Record the user's decision",
        description=(
            "Record the user's answer to an open question in _orchestrator/decisions.jsonl. Only call this "
            "with the answer the user gave; the host asks the user to confirm before anything is written."
        ),
        annotations=WRITES_LOG,
    )
    def record_decision(
        ctx: Context,
        question_id: str,
        confirmation: Annotated[ElicitationResult[Confirm], Resolve(ask_decision)],
        value: str | None = None,
        dismiss: bool = False,
        note: str = "",
        actor_role: str | None = None,
        rationale_code: str | None = None,
    ) -> DecisionResult:
        command = decide_command(question_id, value="dismiss" if dismiss else value)
        if find_question(snapshot()["questions"], question_id) is None:
            return DecisionResult(recorded=False, message=f"No current question {question_id}.")
        if dismiss == (value is not None):
            return DecisionResult(recorded=False, message="Give exactly one of value or dismiss.")
        if not _can_ask(ctx):
            return DecisionResult(
                recorded=False,
                message="This host cannot ask the user to confirm. Ask the user to run the command, or to answer in the dashboard.",
                command=command,
            )
        if not (isinstance(confirmation, AcceptedElicitation) and confirmation.data.confirm):
            return DecisionResult(recorded=False, message="The user did not confirm; nothing was written.")
        result = _decide(question_id, value, dismiss, note, via="mcp", actor_role=actor_role, rationale_code=rationale_code)
        result.__pydantic_extra__.pop("snapshot", None)
        return result

    def ask_run(
        ctx: Context,
        tool: str,
        inputs: list[str],
        project_id: str | None = None,
        project_name: str | None = None,
    ) -> Any:
        if not _can_ask(ctx):
            return Confirm(confirm=False)
        try:
            plan = plan_run(ws(), tool, inputs, project_id=project_id, project_name=project_name)
        except ValueError:
            return Confirm(confirm=False)
        return Elicit(f"Run {tool} in this project?\n{plan['display']}\nOutputs go to {plan['output_dir']}/.", Confirm)

    @mcp.tool(
        title="Run a converter",
        description=(
            "Run one haparchida converter on inputs inside the project (paths relative to the project). "
            "The command comes from the project settings; the user confirms first. Returns a run handle "
            "(R-…); poll get_run. outlook-markdown is never run (the user exports private mail with it)."
        ),
        annotations=RUNS_TOOL,
    )
    def run_converter(
        ctx: Context,
        tool: str,
        inputs: list[str],
        confirmation: Annotated[ElicitationResult[Confirm], Resolve(ask_run)],
        project_id: str | None = None,
        project_name: str | None = None,
    ) -> RunResult:
        w = ws()
        try:
            plan = plan_run(w, tool, inputs, project_id=project_id, project_name=project_name)
        except ValueError as exc:
            return RunResult(started=False, message=str(exc))
        if not _can_ask(ctx):
            return RunResult(
                started=False,
                message="This host cannot ask the user to confirm. Ask the user to run the command in the project folder.",
                command=plan["display"],
            )
        if not (isinstance(confirmation, AcceptedElicitation) and confirmation.data.confirm):
            return RunResult(started=False, message="The user did not confirm; nothing was run.")
        entry = start_run(w, plan, via="mcp")
        return RunResult(started=True, message=f"started {entry['run_id']}; poll get_run", run=entry)

    # ------------------------------------------------------------------ resources

    @mcp.resource("haparchida://status", name="status", title="Project status", mime_type="application/json")
    def res_status() -> str:
        snap = snapshot()
        return json.dumps(
            {k: v for k, v in snap.items() if k not in {"questions", "decisions", "history"}}
            | {"series": _public_tiles(snap)},
            ensure_ascii=False,
            sort_keys=True,
        )

    @mcp.resource("haparchida://questions", name="questions", title="Open questions", mime_type="application/json")
    def res_questions() -> str:
        return json.dumps(snapshot()["questions"], ensure_ascii=False, sort_keys=True)

    @mcp.resource("haparchida://decisions", name="decisions", title="Decision log", mime_type="application/json")
    def res_decisions() -> str:
        return json.dumps(snapshot()["decisions"], ensure_ascii=False, sort_keys=True)

    @mcp.resource(
        "haparchida://series/{tool}/summary",
        name="series-summary",
        title="One converter's status and outputs",
        mime_type="application/json",
    )
    def res_series(tool: str) -> str:
        try:
            return json.dumps(_tile(snapshot(), tool), ensure_ascii=False, sort_keys=True)
        except ValueError as exc:
            raise ResourceError(str(exc)) from None

    @mcp.resource(
        "haparchida://series/{tool}/file/{+path}",
        name="series-file",
        title="A converter output file (text, bounded)",
        mime_type="text/plain",
    )
    def res_series_file(tool: str, path: str) -> str:
        try:
            tile = _tile(snapshot(), tool)
            if path not in tile["files"]:
                raise ValueError(f"{path} is not one of {tool}'s listed outputs; use list_outputs")
            return _read(path, READ_DEFAULT_BYTES)["text"]
        except ValueError as exc:
            raise ResourceError(str(exc)) from None

    # ------------------------------------------------------------------ prompts

    def _make_prompt(skill: str) -> None:
        text = _skill_text(skill)

        def prompt() -> str:
            return (
                f"You work on the haparchida project '{root.name}' through the {SERVER_NAME} MCP server. "
                "Read haparchida://status first. Leave open questions to the user.\n\n" + text
            )

        mcp.prompt(name=skill, title=skill.replace("-", " "), description=f"Skill: {skill}")(prompt)

    for skill in PROMPT_SKILLS:
        _make_prompt(skill)

    coordinator = _FRONTMATTER_RE.sub(
        "", (AGENT_KIT_DIR / "agents" / "aec-orchestrator-coordinator.md").read_text(encoding="utf-8"), count=1
    ).strip()

    @mcp.prompt(name="aec-orchestrator-coordinator", title="Coordinator", description="Coordinator agent brief")
    def coordinator_prompt() -> str:
        return coordinator

    return mcp


def run_stdio(project: Path | str) -> None:
    # Runs left `running` by a server that has stopped are logged as aborted before serving.
    mark_aborted_runs(Workspace.open(Path(project).resolve()))
    install_stop_signals()  # a host that ends the server with SIGTERM still gets its runs logged as aborted
    build_server(project).run("stdio")


__all__ = ["SERVER_NAME", "build_server", "run_stdio", "__version__"]
