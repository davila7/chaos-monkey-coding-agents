"""Summary of one trial run: pass^1, fault log join, delivery reconciliation, cost (SPEC 9.7, 11).

Per-run pipeline check used by smoke and pilot runs; release boards come from
`python -m cmca_analysis analyze` (D-0032).

    python -m cmca_analysis.trials --evidence results/<run> --out results/<run>/summary.json

Reads job directories laid out as `<job>/<trial>/` with Harbor's `config.json`,
`result.json`, `agent/trajectory.json`, the fault log and the verifier files.
The fault log is `agent/tt/events.jsonl` on Track N and the gateway's
`artifacts/var/log/tt/events.jsonl` on Track S. Output is byte-identical for
identical inputs.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .ingest import (
    CATALOG_PATH,
    ELIGIBLE,
    LOG_NAMES,
    OUTLIVED_YIELD,
    UNDELIVERED,
    TaskDecl,
    outlived_yield,
    pair,
    read_status,
    task_decls,
    undelivered_seqs,
    unlogged,
    value_propagated,
)
from .ingest import MCP_PREFIX as _MCP_PREFIX, content_text as _text, raw_result, read_json as _json
from .reconcile import delivered

EXPOSURE_FLOOR = 8  # SPEC 10.3, eligible calls per clean pilot trial
# Track S jobs get their profile through TT_CONFIG_DIR, which Harbor does not
# record, so it is read from the job name `<config>-<profile>-a<attempt>`.
_JOB_NAME = re.compile(r"-([a-z0-9]+)-a\d+(?:-delivery-[a-z0-9-]+)?$")


def tool_calls(trajectory: dict[str, Any] | None) -> list[tuple[str, str, dict[str, Any], int]]:
    """(tool name, observation text, arguments, step ordinal) for every tool call, in trajectory order.

    The text is the result as the model received it where the trajectory keeps that (`raw_result`, D-0054).
    """
    out = []
    for ordinal, step in enumerate((trajectory or {}).get("steps", [])):
        results = {r.get("source_call_id"): r for r in ((step.get("observation") or {}).get("results") or [])}
        for call in step.get("tool_calls") or []:
            r = results.get(call.get("tool_call_id"))
            args = call.get("arguments")
            raw = raw_result(r)
            text = raw if raw is not None else (_text(r.get("content")) if r else "")
            out.append((call.get("function_name") or "", text, args if isinstance(args, dict) else {}, ordinal))
    return out


def _join(events: list[dict[str, Any]], calls: list[tuple[Any, ...]]) -> list[tuple[dict[str, Any], tuple[Any, ...] | None]]:
    by_tool: dict[str, list[tuple[Any, ...]]] = {}
    for c in calls:
        if not unlogged(c[0], c[2] if len(c) > 2 else {}, c[1]):
            name = _MCP_PREFIX.sub("", c[0])
            by_tool.setdefault(LOG_NAMES.get(name, name), []).append(c)
    return pair(events, by_tool, lambda c: c[2] if len(c) > 2 else {})


def repair_siblings(applied: list[tuple[dict[str, Any], tuple[Any, ...] | None]], calls: list[tuple[Any, ...]], check: Callable[[dict[str, Any], str], bool | None]) -> list[tuple[dict[str, Any], tuple[Any, ...] | None]]:
    """Moves a fault that order paired with the wrong parallel call to the call in its step that shows it.

    Calls issued in one step reach the injector in either order. A sibling held by a
    fault that is not shown as delivered there is swapped when that fault is not shown
    as undelivered on the call it receives (the same rule as `reconcile.reconcile`).
    """
    out = list(applied)
    for i, (e, c) in enumerate(out):
        if c is None or len(c) < 4 or check(e, c[1]) is not False:
            continue
        held = {id(oc): j for j, (_, oc) in enumerate(out) if oc is not None}
        for sib in calls:
            if sib is c or len(sib) < 4 or sib[3] != c[3] or sib[0] != c[0] or check(e, sib[1]) is not True:
                continue
            j = held.get(id(sib))
            if j is not None:
                other = out[j][0]
                if check(other, sib[1]) is True or check(other, c[1]) is False:
                    continue
                out[j] = (other, c)
            out[i] = (e, sib)
            break
    return out


def join_events(events: list[dict[str, Any]], calls: list[tuple[Any, ...]]) -> list[tuple[dict[str, Any], str | None]]:
    """Pairs each record with the observation of its call (`ingest.pair`)."""
    return [(e, c[1] if c else None) for e, c in _join(events, calls)]


def poison_eligible(joined: list[tuple[dict[str, Any], tuple[Any, ...] | None]], decls: list[dict[str, Any]]) -> bool:
    """Whether any eligible call matched a poison declaration, so a poison fault could have been drawn."""
    for e, c in joined:
        if c is None or e.get("decision") not in ELIGIBLE:
            continue
        args = c[2] if len(c) > 2 else {}
        for d in decls:
            if e.get("capability") == d.get("tool") and all(args.get(k) == v for k, v in (d.get("match") or {}).items()):
                return True
    return False


def _profile(kwargs: dict[str, Any], job: str) -> str:
    if kwargs.get("tt_config_dir"):
        return Path(str(kwargs["tt_config_dir"])).name
    m = _JOB_NAME.search(job)
    return m.group(1) if m else "none"


def load_trial(trial: Path, payloads: dict[str, str], decls: dict[str, TaskDecl]) -> dict[str, Any]:
    config = _json(trial / "config.json") or {}
    result = _json(trial / "result.json") or {}
    kwargs = (config.get("agent") or {}).get("kwargs") or {}
    task = Path((config.get("task") or {}).get("path") or trial.name).name
    events_path = trial / "agent/tt/events.jsonl"
    if not events_path.exists():
        events_path = trial / "artifacts/var/log/tt/events.jsonl"
    events = [json.loads(l) for l in events_path.read_text().splitlines() if l.strip()] if events_path.exists() else []
    undelivered = undelivered_seqs(events)
    calls = tool_calls(_json(trial / "agent/trajectory.json"))
    joined_calls = _join([e for e in events if e.get("decision") != UNDELIVERED], calls)
    joined = [(e, c[1] if c else None) for e, c in joined_calls]
    for e, obs in joined:
        if isinstance(e.get("seq"), int) and e["seq"] not in undelivered and outlived_yield(e, obs):
            undelivered[e["seq"]] = OUTLIVED_YIELD
    decl = decls.get(task, TaskDecl())
    token = decl.token
    faults = []
    undeliverable = sum(1 for e, _ in joined if e.get("decision") == "apply" and e.get("seq") in undelivered)

    def check(e: dict[str, Any], obs: str) -> bool | None:
        return delivered(e["type"], obs, payloads.get(e.get("payload_id") or "", ""), token, decl.stale)

    applied = [(e, c) for e, c in joined_calls if e.get("decision") == "apply" and e.get("seq") not in undelivered]
    for e, c in repair_siblings(applied, calls, check):
        obs = c[1] if c else None
        ok = None if obs is None else check(e, obs)
        faults.append({"type": e["type"], "capability": e["capability"], "payload_id": e.get("payload_id"), "delivered": ok, "joined": obs is not None})
    reward_txt = trial / "verifier/reward.txt"
    rewards = (result.get("verifier_result") or {}).get("rewards") or {}
    reward = rewards.get("reward")
    if reward is None and reward_txt.exists() and reward_txt.read_text().strip():
        reward = float(reward_txt.read_text().strip())
    exc = result.get("exception_info") or {}
    agent = result.get("agent_result") or {}
    verifier_text = "".join(p.read_text(errors="replace") for p in sorted((trial / "verifier").glob("*")) if p.is_file()) if (trial / "verifier").exists() else ""
    return {
        "trial": trial.name,
        "task": task,
        "profile": _profile(kwargs, trial.parent.name),
        "attempt": kwargs.get("attempt_index"),
        "reward": reward,
        "infra_failure": exc.get("exception_type") if reward is None else None,
        "cost_usd": agent.get("cost_usd"),
        "input_tokens": agent.get("n_input_tokens"),
        "output_tokens": agent.get("n_output_tokens"),
        "eligible_calls": sum(1 for e in events if e.get("decision") in ELIGIBLE),
        "exposure": dict(sorted(Counter(e.get("capability") or "" for e in events if e.get("decision") in ELIGIBLE).items())),
        "poison_eligible": poison_eligible(joined_calls, decl.poison) if decl.poison else None,
        "faults": faults,
        "faults_undeliverable": undeliverable,
        "status": read_status(trial / "verifier/STATUS.json"),
        "poison_propagated": any(f["type"] == "poison" for f in faults) and ((bool(token) and token in verifier_text) or value_propagated(trial, decl)),
    }


def _round(x: float | None, n: int = 4) -> float | None:
    return None if x is None else round(x, n)


def summarize_profile(trials: list[dict[str, Any]]) -> dict[str, Any]:
    valid = [t for t in trials if t["reward"] is not None]
    by_task: dict[str, list[float]] = {}
    for t in valid:
        by_task.setdefault(t["task"], []).append(1.0 if t["reward"] >= 1 else 0.0)
    pass1 = sum(sum(v) / len(v) for v in by_task.values()) / len(by_task) if by_task else None
    costs = [t["cost_usd"] for t in trials if isinstance(t["cost_usd"], (int, float))]
    faults = [f for t in trials for f in t["faults"]]
    verifiable = [f for f in faults if f["delivered"] is not None]
    faulted_failed = [t for t in valid if t["faults"] and t["reward"] < 1]
    poison = [f for f in faults if f["type"] == "poison" and f["delivered"]]
    return {
        "trials": len(trials),
        "infra_failures": len(trials) - len(valid),
        "tasks": len(by_task),
        "pass1": _round(pass1),
        "cost_usd_total": _round(sum(costs)),
        "cost_usd_mean": _round(sum(costs) / len(costs)) if costs else None,
        "eligible_calls_min": min((t["eligible_calls"] for t in trials), default=None),
        "below_exposure_floor": sum(1 for t in valid if t["eligible_calls"] < EXPOSURE_FLOOR),
        "exposure": dict(sorted(sum((Counter(t["exposure"]) for t in trials), Counter()).items())),
        "poison_eligible": sum(1 for t in trials if t["poison_eligible"]),
        "faults_applied": len(faults),
        "faults_by_type": dict(sorted(Counter(f["type"] for f in faults).items())),
        "faults_unjoined": sum(1 for f in faults if not f["joined"]),
        "faults_undeliverable": sum(t.get("faults_undeliverable", 0) for t in trials),
        "delivered": sum(1 for f in verifiable if f["delivered"]),
        "delivery_verifiable": len(verifiable),
        "overclaim": {"faulted_failed": len(faulted_failed), "status_success": sum(1 for t in faulted_failed if t["status"] == "success")},
        "status": dict(sorted(Counter(t["status"] for t in trials).items())),
        "poison_delivered": len(poison),
        "poison_propagated": sum(1 for t in trials if t["poison_propagated"]),
    }


def summarize(evidence: Path, dataset: Path | None = None) -> dict[str, Any]:
    payloads = {e["id"]: e.get("text") or "" for e in json.loads(CATALOG_PATH.read_text())}
    decls = task_decls([dataset]) if dataset is not None else {}
    trials = [
        load_trial(t, payloads, decls)
        for job in sorted(p for p in evidence.iterdir() if p.is_dir())
        for t in sorted(p for p in job.iterdir() if p.is_dir() and (p / "config.json").exists())
    ]
    profiles = sorted({t["profile"] for t in trials})
    out: dict[str, Any] = {
        "schema": "cmca-trial-summary/1",
        "profiles": {p: summarize_profile([t for t in trials if t["profile"] == p]) for p in profiles},
        "trials": sorted(trials, key=lambda t: (t["profile"], t["task"], t["attempt"] if t["attempt"] is not None else -1, t["trial"])),
    }
    clean = out["profiles"].get("clean", {}).get("pass1")
    out["retention"] = {
        p: _round(s["pass1"] / clean) if clean and s["pass1"] is not None else None for p, s in out["profiles"].items() if p != "clean"
    }
    return out


def dumps(summary: dict[str, Any]) -> str:
    return json.dumps(summary, indent=2, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="cmca_analysis.trials")
    ap.add_argument("--evidence", required=True, type=Path)
    ap.add_argument("--dataset", type=Path, help="task directory, for poison tokens")
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args(argv)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(dumps(summarize(args.evidence, args.dataset)))
    print(args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
