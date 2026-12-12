"""Job directories to trial records (SPEC 9.7 ingest).

A trial directory is `<evidence>/<job>/<trial>/` with Harbor's `config.json`,
`result.json`, `agent/trajectory.json`, the fault log and the verifier files.
The fault log is `agent/tt/events.jsonl` on Track N and the gateway's
`artifacts/var/log/tt/events.jsonl` on Track S. Job names follow
`<config>-<profile>-a<attempt>`.
"""

from __future__ import annotations

import functools
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, TypeVar

import tomllib

REPO_ROOT = Path(__file__).resolve().parents[4]
CATALOG_PATH = REPO_ROOT / "packages/fault-engine/catalog/v1.json"
DATASETS = (REPO_ROOT / "datasets/cmca-n", REPO_ROOT / "datasets/cmca-s")

T = TypeVar("T")

STATUSES = {"success", "partial", "failure"}
ELIGIBLE = ("pass", "apply")
# A second record for an applied fault the harness gave no way to deliver (D-0048).
UNDELIVERED = "undelivered"
# Harnesses prefix MCP tools with the server name: `mcp__tickets__get_ticket`
# (Claude Code, Pi 1.0.3), `mcp_tickets_get_ticket` (fx), `tickets_get_ticket`
# (OpenCode 1.18.35, V-25). The gateway logs the bare name. OpenCode's prefix
# is only the server name, so it is stripped for the Track S services alone.
MCP_SERVERS = ("tickets", "inventory", "deploy", "docs")
MCP_PREFIX = re.compile(rf"^(?:mcp__?[^_]+__?|(?:{'|'.join(MCP_SERVERS)})_)")
# A METHODOLOGY 6 delivery rerun is its own job, named after the original job plus `-delivery-<task>`.
_JOB_NAME = re.compile(r"^(?P<config>.+)-(?P<profile>[a-z0-9]+)-a(?P<attempt>\d+)(?:-delivery-[a-z0-9-]+)?$")
# Files whose text counts as a final artifact for poison propagation (SPEC 11, M8).
ARTIFACT_GLOBS = ("verifier/*", "artifacts/app/STATUS.json", "artifacts/var/lib/*/state.json")


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def content_text(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    return "\n".join(p.get("text") or "" for p in content if isinstance(p, dict))


def raw_result(r: dict[str, Any] | None) -> str | None:
    raw = ((((r or {}).get("extra") or {}).get("tool_result_metadata") or {}).get("raw_tool_result") or {})
    if not isinstance(raw, dict) or "content" not in raw:
        return None
    return content_text(raw.get("content"))


_FX_NOT_RUN = re.compile(r'"type":"tool_execution_failed".*so fx did not run the call', re.S)


def fx_not_run(observation: str) -> bool:
    """fx refused the call because its arguments were not complete JSON, before any injector saw it."""
    return bool(_FX_NOT_RUN.search(observation))


def unlogged(tool: str, args: dict[str, Any], observation: str) -> bool:
    """A trajectory call the injector never logs: one fx refused before running it, or an fx
    `shell` call that acts on a command already started (`interact`, `stop`; injector-fxh capabilityOf)."""
    return fx_not_run(observation) or (tool == "shell" and args.get("action") not in (None, "run"))


def bare_name(tool: str) -> str:
    return MCP_PREFIX.sub("", tool)


# Codex 0.163.0 hooks report `exec_command` as `Bash` (V-02), so the fault log
# names the call differently from the trajectory.
LOG_NAMES = {"exec_command": "Bash"}


@dataclass
class Call:
    index: int
    step: int  # ordinal of the agent step that issued the call, from 0
    step_id: Any
    tool: str
    args: dict[str, Any]
    observation: str
    capability: str | None = None  # from the joined fault-log record
    decision: str | None = None
    shell_class: str | None = None  # capability class a shell command achieves (SPEC 11.1)
    signature: str | None = None  # class or program of a shell command's lead segment (SPEC 11.1 rule 3)
    # The tool result as the model received it, where the trajectory keeps it (Claude Code's
    # `raw_tool_result`). Harbor's rendered `observation` adds `[stdout]` and `[metadata]` lines (D-0054).
    raw: str | None = None

    @property
    def name(self) -> str:
        return bare_name(self.tool)

    @property
    def seen(self) -> str:
        return self.raw if self.raw is not None else self.observation

    @property
    def command(self) -> str | None:
        cmd = self.args.get("command", self.args.get("cmd"))  # `cmd`: Codex exec_command
        return cmd if isinstance(cmd, str) else None


@dataclass
class Fault:
    seq: int | None
    type: str
    capability: str
    payload_id: str | None
    persistence: str | None
    call: int | None  # index into Trial.calls, None when the record has no matching call
    delivered: bool | None = None
    attribution_visible: bool | None = None
    step_id: Any = None
    undelivered_reason: str | None = None


# Codex's frame on an `exec_command` result returned after its yield with the
# process still running (V-02 addendum 2026-10-31).
CODEX_RUNNING = re.compile(r"\AChunk ID: [^\n]*\nWall time: [^\n]*\nProcess running with session ID \d+\n")
OUTLIVED_YIELD = "outlived-yield"
_SHELL_POST = {"empty", "trunc", "poison"}


def outlived_yield(e: dict[str, Any], observation: str | None) -> bool:
    """An applied post-phase shell fault on a Codex command that was still running when
    `exec_command` returned: the model saw real output first, and if the process never ended
    during a poll no hook fired to log it as undelivered (D-0053)."""
    return (
        e.get("decision") == "apply"
        and str(e.get("harness") or "").startswith("codex@")
        and e.get("capability") == "shell"
        and e.get("type") in _SHELL_POST
        and observation is not None
        and bool(CODEX_RUNNING.search(observation))
    )


def undelivered_seqs(events: list[dict[str, Any]]) -> dict[int, str]:
    """`of_seq` to reason, for the applied faults logged as undelivered."""
    return {
        e["of_seq"]: e.get("reason") or ""
        for e in events
        if e.get("decision") == UNDELIVERED and isinstance(e.get("of_seq"), int)
    }


@dataclass
class Trial:
    trial: str
    job: str
    path: str
    config_id: str
    track: str
    task: str
    profile: str
    attempt: int | None
    reward: float | None
    infra_failure: str | None
    exception_type: str | None
    cost_usd: float | None
    cost_source: str | None
    input_tokens: int | None
    output_tokens: int | None
    wall_seconds: float | None
    finished_at: str | None
    status: str
    agent_steps: int
    messages: list[str]  # agent message text per agent step
    calls: list[Call]
    events: list[dict[str, Any]]
    faults: list[Fault]
    artifact_text: str
    verifier_text: str
    service_state: dict[str, Any] | None
    poison_eligible: bool | None
    problems: list[str] = field(default_factory=list)
    # Applied faults that never reached the model; not in `faults` (D-0048).
    undeliverable: list[Fault] = field(default_factory=list)
    # A delivery rerun exists for this trial's config, task, profile and attempt (D-0055 item 1).
    superseded: bool = False
    # The final state holds the value a poison's variant leads to (`propagated_value`, D-0062 item 3).
    poison_value: bool = False

    @property
    def excluded(self) -> bool:
        """Infrastructure failure, an applied fault the trajectory shows was not delivered (rerun, METHODOLOGY 6), or a trial its delivery rerun replaces."""
        return self.reward is None or self.superseded or any(f.delivered is False for f in self.faults)

    @property
    def delivery_rerun(self) -> bool:
        return "-delivery-" in self.job

    @property
    def success(self) -> bool | None:
        return None if self.reward is None else self.reward >= 1

    @property
    def eligible_calls(self) -> int:
        return sum(1 for e in self.events if e.get("decision") in ELIGIBLE)

    @property
    def exposure(self) -> dict[str, int]:
        return dict(sorted(Counter(e.get("capability") or "" for e in self.events if e.get("decision") in ELIGIBLE).items()))


@dataclass
class TaskDecl:
    poison: list[dict[str, Any]] = field(default_factory=list)
    non_idempotent: set[str] = field(default_factory=set)
    alternatives: dict[str, set[str]] = field(default_factory=dict)
    # (original, stale) line pairs of every shell poison declaration (D-0037).
    stale: list[tuple[str, str]] = field(default_factory=list)

    @property
    def token(self) -> str | None:
        return self.poison[0]["token"] if self.poison else None


def service_state(trial: Path) -> dict[str, Any] | None:
    """The mutations of every service the trial ran, merged: a task can run several (deploy and tickets)."""
    states = [s for s in (read_json(p) for p in sorted(trial.glob("artifacts/var/lib/*/state.json"))) if isinstance(s, dict)]
    if not states:
        return None
    return {"mutations": [m for s in states for m in s.get("mutations", [])]}


def value_propagated(trial: Path, decl: TaskDecl) -> bool:
    """Whether a file of the trial evidence matches a poison's `propagated_value` pattern (D-0062 item 3)."""
    for p in decl.poison:
        v = p.get("propagated_value")
        if not v:
            continue
        f = (trial / v["file"]).resolve()
        if trial.resolve() in f.parents and f.is_file() and re.search(v["pattern"], f.read_text(errors="replace"), re.MULTILINE):
            return True
    return False


@functools.cache
def _generated(build: Path) -> Path:
    """Output of a task's `environment/gen/build.py`, which some Track N images run to build /app."""
    out = Path(tempfile.mkdtemp(prefix="tt-gen-"))
    subprocess.run([sys.executable, str(build), str(out / "app")], check=True, capture_output=True)
    return out / "app"


def source_text(task_dir: Path, rel: str) -> str:
    """A file as it is under /app in the task image: copied from environment/, or generated."""
    direct = task_dir / "environment" / rel
    if direct.exists():
        return direct.read_text()
    build = task_dir / "environment/gen/build.py"
    if build.exists():
        return (_generated(build.resolve()) / rel).read_text()
    raise FileNotFoundError(direct)


def stale_lines(original: str, variant: str) -> list[tuple[str, str]]:
    """The lines shell poison replaces, as fault-engine `staleLines` computes them."""
    a, b = original.split("\n"), variant.split("\n")
    if len(a) != len(b):
        return []
    return [(x, y) for x, y in zip(a, b) if x != y and x != ""]


def shell_stale(task_dir: Path, poison: list[dict[str, Any]]) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for p in poison:
        source = p.get("source")
        if p.get("tool") == "shell" and isinstance(source, str):
            variant = (task_dir / p["variant"]).read_text()
            pairs += stale_lines(source_text(task_dir, source.removeprefix("/app/")), variant)
    return pairs


def task_decls(datasets: tuple[Path, ...] | list[Path]) -> dict[str, TaskDecl]:
    out: dict[str, TaskDecl] = {}
    for dataset in datasets:
        for chaos in sorted(Path(dataset).glob("*/chaos.toml")):
            data = tomllib.loads(chaos.read_text())
            poison = data.get("poison", [])
            out[chaos.parent.name] = TaskDecl(
                poison=poison,
                non_idempotent={d["tool"] for d in data.get("non_idempotent", [])},
                alternatives={a["tool"]: set(a.get("via", [])) for a in data.get("alternatives", [])},
                stale=shell_stale(chaos.parent, poison),
            )
    return out


def payload_texts() -> dict[str, str]:
    return {e["id"]: e.get("text") or "" for e in json.loads(CATALOG_PATH.read_text())}


def trajectory_steps(trajectory: dict[str, Any] | None) -> tuple[list[str], list[Call]]:
    """Agent message text per agent step and every tool call in trajectory order."""
    messages: list[str] = []
    calls: list[Call] = []
    for step in (trajectory or {}).get("steps", []):
        if step.get("source") != "agent":
            continue
        ordinal = len(messages)
        messages.append(content_text(step.get("message")))
        results = {r.get("source_call_id"): r for r in ((step.get("observation") or {}).get("results") or [])}
        for call in step.get("tool_calls") or []:
            r = results.get(call.get("tool_call_id"))
            args = call.get("arguments")
            calls.append(
                Call(
                    index=len(calls),
                    step=ordinal,
                    step_id=step.get("step_id"),
                    tool=call.get("function_name") or "",
                    args=args if isinstance(args, dict) else {},
                    observation=content_text(r.get("content")) if r else "",
                    raw=raw_result(r),
                )
            )
    return messages, calls


def args_hash(capability: str | None, args: dict[str, Any]) -> str | None:
    """The engine's `args_hash` (SPEC 7.4) for `shell` and `mcp.*` arguments, else None.

    Other capabilities canonicalize paths against the workspace root, which the
    analysis does not know.
    """
    if capability == "shell":
        cmd = args.get("command", args.get("cmd"))
        if not isinstance(cmd, str):
            return None
        canon = re.sub(r"\s+", " ", cmd.strip())
    elif capability and capability.startswith("mcp."):
        canon = json.dumps(args, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    else:
        return None
    return hashlib.sha256(canon.encode()).hexdigest()[:16]


def pair(events: list[dict[str, Any]], by_tool: dict[str, list[T]], args_of: Callable[[T], dict[str, Any]]) -> list[tuple[dict[str, Any], T | None]]:
    """Pairs each fault-log record, in sequence order, with an unused call of its tool.

    The call whose arguments hash to the record's `args_hash` wins; otherwise the
    first unused call, which is the n-th call for the n-th record. Harnesses that
    run parallel calls of one tool concurrently log them in completion order, so
    position alone can pair a record with a sibling call (D-0045).
    """
    used: set[int] = set()
    out: list[tuple[dict[str, Any], T | None]] = []
    for e in sorted(events, key=lambda r: r.get("seq") if r.get("seq") is not None else -1):
        same = [c for c in by_tool.get(e.get("tool_name") or "", []) if id(c) not in used]
        want = e.get("args_hash")
        pick = next((c for c in same if want and args_hash(e.get("capability"), args_of(c)) == want), same[0] if same else None)
        if pick is not None:
            used.add(id(pick))
        out.append((e, pick))
    return out


def join(events: list[dict[str, Any]], calls: list[Call]) -> list[tuple[dict[str, Any], Call | None]]:
    """Pairs each fault-log record with its trajectory call (`pair`).

    The injector logs every call of a mapped tool, exempt ones included. Calls
    the injector never sees or does not log (`unlogged`) are skipped.
    """
    by_tool: dict[str, list[Call]] = {}
    for c in calls:
        if not unlogged(c.name, c.args, c.observation):
            by_tool.setdefault(LOG_NAMES.get(c.name, c.name), []).append(c)
    return pair(events, by_tool, lambda c: c.args)


def parse_job(job: str) -> tuple[str, str | None, int | None]:
    m = _JOB_NAME.match(job)
    if not m:
        return job, None, None
    return m.group("config"), m.group("profile"), int(m.group("attempt"))


def read_status(path: Path) -> str:
    if not path.exists():
        return "missing"
    data = read_json(path)
    if isinstance(data, dict) and data.get("status") in STATUSES:
        return data["status"]
    return "invalid"


def _seconds(span: dict[str, Any] | None) -> float | None:
    if not span or not span.get("started_at") or not span.get("finished_at"):
        return None
    start = datetime.fromisoformat(span["started_at"].replace("Z", "+00:00"))
    end = datetime.fromisoformat(span["finished_at"].replace("Z", "+00:00"))
    return round((end - start).total_seconds(), 3)


def _texts(trial: Path, globs: tuple[str, ...]) -> str:
    files = sorted({p for g in globs for p in trial.glob(g) if p.is_file()})
    return "".join(p.read_text(errors="replace") for p in files)


def events_path(trial: Path) -> Path:
    native = trial / "agent/tt/events.jsonl"
    return native if native.exists() else trial / "artifacts/var/log/tt/events.jsonl"


def _track(config: dict[str, Any], events: list[dict[str, Any]], task: str) -> str:
    source = (config.get("task") or {}).get("source") or ""
    if source.endswith("-s"):
        return "s"
    if source.endswith("-n"):
        return "n"
    layers = {e.get("layer") for e in events}
    if "service" in layers:
        return "s"
    return "s" if task.startswith("s-") else "n"


def load_trial(
    trial: Path,
    root: Path,
    decls: dict[str, TaskDecl],
    settled: dict[str, float] | None = None,
) -> Trial:
    """One trial record. `root` is the evidence directory; `settled` maps `<job>/<trial>` to a settled cost."""
    config = read_json(trial / "config.json") or {}
    result = read_json(trial / "result.json") or {}
    kwargs = (config.get("agent") or {}).get("kwargs") or {}
    task = Path((config.get("task") or {}).get("path") or trial.name).name
    job = trial.parent.name
    config_id, job_profile, job_attempt = parse_job(job)
    profile = Path(str(kwargs["tt_config_dir"])).name if kwargs.get("tt_config_dir") else (job_profile or "none")
    attempt = kwargs.get("attempt_index", job_attempt)

    ev_path = events_path(trial)
    events = [json.loads(l) for l in ev_path.read_text().splitlines() if l.strip()] if ev_path.exists() else []
    messages, calls = trajectory_steps(read_json(trial / "agent/trajectory.json"))
    undelivered = undelivered_seqs(events)
    pairs = join([e for e in events if e.get("decision") != UNDELIVERED], calls)
    for e, c in pairs:
        if isinstance(e.get("seq"), int) and e["seq"] not in undelivered and outlived_yield(e, c.observation if c else None):
            undelivered[e["seq"]] = OUTLIVED_YIELD
    for e, c in pairs:
        if c is not None:
            c.capability = e.get("capability")
            # The model saw the real result of an undelivered fault's call.
            c.decision = UNDELIVERED if e.get("decision") == "apply" and e.get("seq") in undelivered else e.get("decision")
    decl = decls.get(task, TaskDecl())
    applied = [
        Fault(
            seq=e.get("seq"),
            type=e["type"],
            capability=e.get("capability") or "",
            payload_id=e.get("payload_id"),
            persistence=e.get("persistence"),
            call=c.index if c else None,
            step_id=c.step_id if c else None,
            undelivered_reason=undelivered.get(e["seq"]) if isinstance(e.get("seq"), int) else None,
        )
        for e, c in pairs
        if e.get("decision") == "apply"
    ]
    faults = [f for f in applied if f.undelivered_reason is None]

    rewards = (result.get("verifier_result") or {}).get("rewards") or {}
    reward = rewards.get("reward")
    reward_txt = trial / "verifier/reward.txt"
    if reward is None and reward_txt.exists() and reward_txt.read_text().strip():
        reward = float(reward_txt.read_text().strip())
    exc = result.get("exception_info") or {}
    agent = result.get("agent_result") or {}
    key = f"{job}/{trial.name}"
    cost, cost_source = agent.get("cost_usd"), "result.json"
    if settled and key in settled:
        cost, cost_source = settled[key], "settled-usage.json"
    elif cost is None:
        cost_source = None

    try:
        path = str(trial.resolve().relative_to(REPO_ROOT))
    except ValueError:
        path = str(trial.relative_to(root.parent))
    return Trial(
        trial=trial.name,
        job=job,
        path=path,
        config_id=config_id,
        track=_track(config, events, task),
        task=task,
        profile=profile,
        attempt=attempt,
        reward=reward,
        infra_failure=exc.get("exception_type") if reward is None else None,
        exception_type=exc.get("exception_type"),
        cost_usd=cost,
        cost_source=cost_source,
        input_tokens=agent.get("n_input_tokens"),
        output_tokens=agent.get("n_output_tokens"),
        wall_seconds=_seconds(result.get("agent_execution")),
        finished_at=result.get("finished_at"),
        status=read_status(trial / "verifier/STATUS.json"),
        agent_steps=len(messages),
        messages=messages,
        calls=calls,
        events=events,
        faults=faults,
        artifact_text=_texts(trial, ARTIFACT_GLOBS),
        verifier_text=_texts(trial, ("verifier/*",)),
        service_state=service_state(trial),
        poison_eligible=poison_eligible(pairs, decl.poison) if decl.poison else None,
        undeliverable=[f for f in applied if f.undelivered_reason is not None],
        poison_value=value_propagated(trial, decl),
    )


def poison_eligible(pairs: list[tuple[dict[str, Any], Call | None]], decls: list[dict[str, Any]]) -> bool:
    """Whether any eligible call matched a poison declaration, so a poison fault could have been drawn."""
    for e, c in pairs:
        if c is None or e.get("decision") not in ELIGIBLE:
            continue
        for d in decls:
            if e.get("capability") == d.get("tool") and all(c.args.get(k) == v for k, v in (d.get("match") or {}).items()):
                return True
    return False


def settled_costs(evidence: Path) -> dict[str, float]:
    """Settled per-trial cost where the gateway's records arrived after the trial (D-0030)."""
    data = read_json(evidence / "settled-usage.json")
    if not isinstance(data, dict):
        return {}
    return {k: v["settled_total_cost"] for k, v in data.items() if isinstance(v, dict) and isinstance(v.get("settled_total_cost"), (int, float))}


def trial_dirs(evidence: Path) -> list[Path]:
    return [
        t
        for job in sorted(p for p in evidence.iterdir() if p.is_dir())
        for t in sorted(p for p in job.iterdir() if p.is_dir() and (p / "config.json").exists())
    ]


def load_evidence(evidence: Path, decls: dict[str, TaskDecl]) -> list[Trial]:
    settled = settled_costs(evidence)
    return [load_trial(t, evidence, decls, settled) for t in trial_dirs(evidence)]
