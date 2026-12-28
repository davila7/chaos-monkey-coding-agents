"""fx on Tracks S and N: Harbor's `fx` agent plus session collection and an ATIF trajectory.

On Track S the gateway in the task's compose file applies the faults. On Track N
(D-0065) the injector of packages/injector-fxh runs as a PreToolUse and
PostToolUse command hook from `~/.fx/hooks.json`. Command hooks exist only in
fx's dev channel builds, behind `experimental.hooks`, and a hook runs once its
folder is trusted (`fx hook trust`, V-31); stable 0.0.21 drops them at build
time, and fx 0.0.13 had none and Track N ran on the
fxh fork (D-0040). This agent pins the release archive by checksum, copies the
fx session journal into `/logs/agent` after the run, and converts it to ATIF (V-09).
"""

import json
import shlex
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from harbor.agents.installed.fx import Fx, FxOptions
from harbor.models.trajectories import Agent, FinalMetrics, Observation, ObservationResult, Step, ToolCall, Trajectory

from cmca_harbor.common import REMOTE_CA, REMOTE_ROOT, TtAgentMixin, TtOptions

RELEASES = "https://releases.fx.sh"
# sha256 of fx-linux-<arch>.tar.gz for stable releases, of the `fx` binary inside
# it for dev builds (the GitHub release of 0.0.21 has a .sha256 that agrees).
ARCHIVES = {
    # Dev channel build of 0.0.21 (releases.fx.sh/dev.json on 2026-12-27, build 6292);
    # `fx --version` prints 0.0.21-3ffb4c0 (dev). Its archive was re-uploaded at
    # 22:08Z with a new tar header and the same binary, so dev pins are of the binary.
    "0.0.21-dev.3ffb4c0": {
        "x86_64": "7e1f1dafe850a396c225be1fd238957596ddcd42d18d492a92c54d61c640060f",
        "aarch64": "0cb7c9880745cff4df39d02c4326133ae34f1915758512932bde2b92fdadbd3b",
    },
    "0.0.21": {
        "x86_64": "60aed37d851e524c262187e4b7a3403ed6a85581f0dbf735a1f71b01467a22b1",
        "aarch64": "4577b9ee7bdd052a4ff77301b7205ddf39fad1ad7060a1535e9a9b18ef015bfa",
    },
    "0.0.13": {
        "x86_64": "53a3b30ce1541048f8fa4b42b7bc68161466bb2e3708db104449a58af3807430",
        "aarch64": "78f6a8171193a1d2033f93d1b5a2940ea4a62147daf60a37ae670a9bf85f12e9",
    },
}
# Full commit of each dev build; its archives live under dev/<commit>/.
DEV_COMMITS = {"3ffb4c0": "3ffb4c07e7b3d5398905289bcb20983017ec8351"}
SESSION_DIR = "fx-session"
# Built-in tools the injector maps to a capability class (packages/injector-fxh).
HOOK_TOOLS = "read_file|write_file|edit_file|grep_files|glob_files|shell"
GENERATION_URL = "https://ai-gateway.vercel.sh/v1/generation?id={}"


class ChaosFxOptions(FxOptions, TtOptions):
    pass


def archive_base(version: str) -> str:
    """Release folder of a pinned version: v<x.y.z>/ for stable, dev/<commit>/ for `<x.y.z>-dev.<short>`."""
    base, _, short = version.partition("-dev.")
    if short:
        return f"{RELEASES}/dev/{DEV_COMMITS[short]}"
    return f"{RELEASES}/v{base}"


def _text(result: dict[str, Any], session: Path) -> str:
    ref = result.get("artifact_ref")
    if ref:
        # Up to 0.0.13 under tool-results/<ref>; 0.0.21 keeps blobs/<sha256> for ref "result-<sha256>.txt".
        for path in (session / "tool-results" / ref, session / "blobs" / ref.removeprefix("result-").removesuffix(".txt")):
            if path.exists():
                return path.read_text(errors="replace")
    return result.get("preview") or ""


def session_root(session: Path) -> Path:
    """The folder that holds the journal: `session` itself, or its one subfolder
    when a 0.0.21 session was collected one level too high."""
    if (session / "events.jsonl").exists() or (session / "log.jsonl").exists():
        return session
    nested = sorted(session.glob("*/log.jsonl"))
    return nested[0].parent if len(nested) == 1 else session


def journal_events(session: Path) -> tuple[list[tuple[str, dict[str, Any]]], list[str]]:
    """Items and generation ids of a session, from `events.jsonl` (fx 0.0.13,
    schema_version 3) or `log.jsonl` (fx 0.0.21, journal v1)."""
    session = session_root(session)
    events_file = session / "events.jsonl"
    if events_file.exists():
        out = []
        for line in events_file.read_text().splitlines():
            if line.strip():
                ((kind, body),) = json.loads(line)["event"].items()
                out.append((kind, body))
        return out, []
    items: list[tuple[str, dict[str, Any]]] = []
    generations: list[str] = []
    log = session / "log.jsonl"
    if not log.exists():
        return [], []
    for line in log.read_text().splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        if rec.get("kind") != "item":
            continue
        data = rec.get("data") or {}
        if rec.get("type") == "model_call":
            if data.get("generation_id"):
                generations.append(data["generation_id"])
        else:
            items.append((rec.get("type", ""), data))
    return items, generations


def settle_generations(generations: list[str], fetch: Callable[[str], dict[str, Any] | None]) -> dict[str, Any] | None:
    """Cost and cache reads summed over AI Gateway generation records; None when a lookup fails."""
    cost, cached = 0.0, 0
    for gid in generations:
        g = fetch(gid)
        if g is None:
            return None
        cost += float(g.get("total_cost") or 0)
        cached += int(g.get("native_tokens_cached") or 0)
    return {"total_cost": cost, "cache_read_tokens": cached}


def settle_usage(snapshot: dict[str, Any], fetch: Callable[[str], dict[str, Any] | None]) -> dict[str, Any] | None:
    """Cost and cache reads with fx's unsettled generations resolved; None when a lookup fails.

    fx copies `usage-v2.json` before its billing settles: requests still in
    `snapshot.pending` are missing from `total_cost` (V-08).
    """
    cost = float(snapshot.get("total_cost") or 0)
    cached = int(snapshot.get("cache_read_tokens") or 0)
    for pending in snapshot.get("pending") or []:
        g = fetch(pending["id"])
        if g is None:
            return None
        cost += float(g.get("total_cost") or 0)
        cached += int(g.get("native_tokens_cached") or 0)
    return {"total_cost": cost, "cache_read_tokens": cached}


def gateway_generation(api_key: str, attempts: int = 12, sleep: Callable[[float], None] = time.sleep) -> Callable[[str], dict[str, Any] | None]:
    # A generation record can take minutes to appear (404 until then, V-08); the
    # default waits about three minutes per missing record.
    def fetch(generation_id: str) -> dict[str, Any] | None:
        req = urllib.request.Request(GENERATION_URL.format(generation_id), headers={"Authorization": f"Bearer {api_key}"})
        for i in range(attempts):
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return json.load(r).get("data")
            except (OSError, ValueError):
                if i < attempts - 1:
                    sleep(min(5 * (i + 1), 20))
        return None

    return fetch


def session_to_atif(
    session: Path, *, version: str, model: str | None, usage: dict[str, Any] | None = None, settled: dict[str, Any] | None = None
) -> Trajectory | None:
    """ATIF from an fx `sessions/<id>/` directory (`journal_events`), or None when it has no steps.

    `usage` is the `usage` object of fx's `--json` output (token totals over every
    request); `settled` comes from `settle_usage`. Without `settled`, a cost is
    reported only when the snapshot has nothing pending.
    """
    session = session_root(session)
    events, _ = journal_events(session)
    steps: list[Step] = []
    pending: dict[str, Step] = {}

    def add(**kw) -> Step:
        s = Step(step_id=len(steps) + 1, **kw)
        steps.append(s)
        return s

    current: Step | None = None
    for kind, body in events:
        if kind == "user":
            current = None
            add(source="user", message=body.get("text", ""))
        elif kind == "assistant":
            current = add(source="agent", model_name=model, message=body.get("text", ""))
        elif kind == "tool_call":
            if current is None:
                current = add(source="agent", model_name=model, message="")
            try:
                args = json.loads(body.get("arguments_json") or "{}")
            except ValueError:
                args = {"_raw": body.get("arguments_json")}
            name = body["tool_name"]
            # fx 0.0.21 runs MCP tools through `toolbox` ({"run": <tool>, "arguments": {...}});
            # the trajectory names the tool that ran, as fx 0.0.13 did.
            if name == "toolbox" and isinstance(args, dict) and isinstance(args.get("run"), str):
                name, args = args["run"], args.get("arguments") or {}
            call = ToolCall(tool_call_id=body["call_id"], function_name=name, arguments=args if isinstance(args, dict) else {"_value": args})
            current.tool_calls = [*(current.tool_calls or []), call]
            pending[body["call_id"]] = current
        elif kind == "tool_result":
            owner = pending.get(body["call_id"])
            if owner is None:
                continue
            res = ObservationResult(source_call_id=body["call_id"], content=_text(body, session), extra={"status": body.get("status")})
            owner.observation = Observation(results=[*(owner.observation.results if owner.observation else []), res])
    snapshot: dict[str, Any] = {}
    usage_file = session / "usage-v2.json"
    if usage_file.exists():
        snapshot = json.loads(usage_file.read_text()).get("snapshot", {})
    if settled is None and not snapshot.get("pending"):
        settled = {"total_cost": snapshot.get("total_cost"), "cache_read_tokens": snapshot.get("cache_read_tokens")}
    usage = usage or {}
    final = FinalMetrics(
        total_prompt_tokens=usage.get("input_tokens", snapshot.get("input_tokens")),
        total_completion_tokens=usage.get("output_tokens", snapshot.get("output_tokens")),
        total_cached_tokens=(settled or {}).get("cache_read_tokens"),
        total_cost_usd=(settled or {}).get("total_cost"),
        total_steps=len(steps),
    )
    # A run that died before its first step (provider unreachable) has no valid ATIF; raising here would cancel the whole job.
    if not steps:
        return None
    return Trajectory(
        schema_version="ATIF-v1.5",
        session_id=session.name,
        agent=Agent(name="fx", version=version, model_name=model),
        steps=steps,
        final_metrics=final,
    )


class ChaosFx(TtAgentMixin, Fx):
    options_model = ChaosFxOptions
    HARNESS_DIR = "fxh"

    @staticmethod
    def name() -> str:
        return "chaos-fx"

    def resolve_env_vars(self) -> dict[str, str]:
        # AI Gateway retries a failed model request on every provider of the model,
        # even a non-retryable 400 (V-08). Pinning the provider named in the model id
        # makes fx send `providerOptions.gateway.only`, so one request is one attempt.
        env = super().resolve_env_vars()
        provider = (self.model_name or "").removeprefix("vercel_ai_gateway/").partition("/")[0]
        if provider and "FX_PROVIDER_ORDER" not in env:
            env["FX_PROVIDER_ORDER"] = provider
            env["FX_PROVIDER_STRICT"] = "1"
        return env

    async def _trust_extra_ca(self, environment) -> None:
        if not self.options.extra_ca_cert:
            return
        await self.exec_as_root(environment, command=f"mkdir -p {REMOTE_ROOT}")
        await environment.upload_file(Path(self.options.extra_ca_cert), REMOTE_CA)
        await self.exec_as_root(environment, command=f"cat {REMOTE_CA} >> /etc/ssl/certs/ca-certificates.crt")

    async def install(self, environment) -> None:
        version = (self._version or "").removeprefix("v")
        sums = ARCHIVES.get(version)
        if sums is None:
            raise ValueError(f"fx {version!r}: no pinned checksum; add it to cmca_harbor.fx.ARCHIVES")
        deps = ("curl", "bash", "ca_certificates", "tar", "coreutils", "tmux")
        # Node runs the injector, as for the Claude Code and OpenCode agents.
        await self.ensure_system_dependencies(environment, deps + (("nodejs",) if self._tt_active() else ()))
        await self._trust_extra_ca(environment)
        cases = " ".join(f"{arch}) sum={sha};;" for arch, sha in sums.items())
        dev = "-dev." in version

        def check(path: str) -> str:
            return f'echo "$sum  {path}" | sha256sum -c -; '

        script = (
            "set -euo pipefail; "
            f'case "$(uname -m)" in amd64) a=x86_64;; arm64) a=aarch64;; *) a=$(uname -m);; esac; '
            f'case "$a" in {cases} *) echo "unsupported arch $a" >&2; exit 1;; esac; '
            f"t=$(mktemp -d); curl -fsSL {archive_base(version)}/fx-linux-$a.tar.gz -o $t/fx.tgz; "
            f'{check("$t/fx.tgz") if not dev else ""}'
            "tar -xzf $t/fx.tgz -C $t; "
            f'{check("$t/fx") if dev else ""}'
            'mkdir -p "$HOME/.local/bin"; mv $t/fx "$HOME/.local/bin/fx"; '
            f"{self._PATH_EXPORT}; fx --version"
        )
        await self.exec_as_agent(environment, command=script)
        await self._configure(environment)

    def _settings(self) -> dict[str, Any]:
        settings: dict[str, Any] = {"effort": self.options.reasoning_effort} if self.options.reasoning_effort is not None else {}
        if self._hooks():
            settings["experimental"] = {"hooks": True}
        return settings

    def _hooks(self) -> dict[str, Any] | None:
        if not self._tt_active():
            return None
        command = f"node {REMOTE_ROOT}/{self.HARNESS_DIR}/index.cjs"
        group = [{"matcher": HOOK_TOOLS, "hooks": [{"type": "command", "command": command, "timeout": 30}]}]
        # fx 0.0.21 reports a failed call as PostToolUseFailure, not PostToolUse.
        return {"hooks": {"PreToolUse": group, "PostToolUse": group, "PostToolUseFailure": group}}

    async def _configure(self, environment) -> None:
        """The parent install after its download: settings, skills, MCP servers."""
        settings = self._settings()
        if settings:
            await self._upload_config_text(
                environment, content=json.dumps(settings), remote_path="/tmp/fx-settings.json", filename="settings.json"
            )
            await self.exec_as_agent(environment, command='mkdir -p "$HOME/.fx" && mv /tmp/fx-settings.json "$HOME/.fx/settings.json"')
        hooks = self._hooks()
        if hooks:
            await self._upload_config_text(environment, content=json.dumps(hooks), remote_path="/tmp/fx-hooks.json", filename="hooks.json")
            # Trust is per folder and per hook content; the tasks run in /app.
            await self.exec_as_agent(
                environment,
                command=f'mkdir -p "$HOME/.fx" && mv /tmp/fx-hooks.json "$HOME/.fx/hooks.json" && cd /app && {self._PATH_EXPORT}; fx hook trust',
            )
        skills = self._build_register_skills_command()
        if skills:
            await self.exec_as_agent(environment, command=skills)
        if self.mcp_servers:
            await self._upload_config_text(environment, content=self._build_mcp_config(), remote_path="/tmp/fx-mcp.json", filename="mcp.json")
            await self.exec_as_agent(environment, command='mkdir -p "$HOME/.fx" && mv /tmp/fx-mcp.json "$HOME/.fx/mcp.json" && chmod 600 "$HOME/.fx/mcp.json"')

    async def run(self, instruction, environment, context) -> None:
        env = await self._tt_prepare(environment)
        try:
            with environment.scoped_exec_env(env):
                await super().run(instruction, environment, context)
        finally:
            out = f"/logs/agent/{SESSION_DIR}"
            # The session id is in fx.json; when the run died before writing it, take the newest session.
            pick = (
                "id=$(python3 -c 'import json,sys; print(json.load(open(\"/logs/agent/fx.json\")).get(\"session_id\",\"\"))' 2>/dev/null || true); "
                # 0.0.13 keeps sessions/<id>/; 0.0.21 nests them one level deeper.
                'd=""; [ -n "$id" ] && d=$(find "$HOME/.fx/sessions" -maxdepth 3 -type d -name "$id" 2>/dev/null | head -1); '
                '[ -n "$d" ] || d=$(ls -dt "$HOME"/.fx/sessions/*/ 2>/dev/null | head -1); '
                f'if [ -n "$d" ]; then mkdir -p {shlex.quote(out)} && cp -r "$d"/. {shlex.quote(out)}/; fi'
            )
            await self.exec_as_agent(environment, command=pick)

    def populate_context_post_run(self, context) -> None:
        if self._tt_active():
            self._tt_metadata(context)
        session = self.logs_dir / SESSION_DIR
        summary_path = self.logs_dir / self._OUTPUT_FILENAME
        summary: dict[str, Any] = {}
        if summary_path.exists():
            try:
                summary = json.loads(summary_path.read_text())
            except ValueError:
                summary = {}
        session = session_root(session)
        if not ((session / "events.jsonl").exists() or (session / "log.jsonl").exists()):
            return
        settled = None
        usage_file = session / "usage-v2.json"
        if usage_file.exists() and self.model_connection.api_key:
            snapshot = json.loads(usage_file.read_text()).get("snapshot", {})
            settled = settle_usage(snapshot, gateway_generation(self.model_connection.api_key))
        elif self.model_connection.api_key:
            _, generations = journal_events(session)
            if generations:
                settled = settle_generations(generations, gateway_generation(self.model_connection.api_key))
        traj = session_to_atif(
            session, version=self._version or "", model=summary.get("model") or self.model_name, usage=summary.get("usage"), settled=settled
        )
        if traj is None:
            return
        (self.logs_dir / "trajectory.json").write_text(json.dumps(traj.to_json_dict(), indent=2))
        fm = traj.final_metrics
        if fm is not None:
            context.n_input_tokens = fm.total_prompt_tokens
            context.n_output_tokens = fm.total_completion_tokens
            context.n_cache_tokens = fm.total_cached_tokens
            context.cost_usd = fm.total_cost_usd
