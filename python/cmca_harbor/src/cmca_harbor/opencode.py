import copy
import json
import shlex
from typing import Any

from harbor.agents.installed.base import NonZeroAgentExitCodeError, with_prompt_template
from harbor.agents.installed.node_install import nvm_node_install_snippet
from harbor.agents.installed.opencode import OpenCode, OpenCodeOptions

from cmca_harbor.common import REMOTE_ROOT, TtAgentMixin, TtOptions

# OpenCode 2.x is a separate npm package (@opencode/cli) that Harbor 0.24 does
# not know. Harbor 0.31's OpenCodeV2 agent installs it into a private prefix
# and launches it this way; ChaosOpenCode follows it on Harbor 0.24 (V-33).
_NVM = "[ ! -f ~/.nvm/nvm.sh ] || . ~/.nvm/nvm.sh; "
_PREFIX = '"$HOME/.harbor/agents/opencode-v2"'
_BINARY = '"$HOME/.harbor/agents/opencode-v2/node_modules/.bin/opencode"'


class ChaosOpenCodeOptions(OpenCodeOptions, TtOptions):
    pass


class ChaosOpenCode(TtAgentMixin, OpenCode):
    """OpenCode 2.x with the plugin directory listed in its native config."""

    options_model = ChaosOpenCodeOptions
    HARNESS_DIR = "oc"

    @staticmethod
    def name() -> str:
        return "chaos-opencode"

    def get_version_command(self) -> str | None:
        return f"{_NVM}{_BINARY} --version"

    async def install(self, environment) -> None:
        # The system bundle must exist before the CA is appended to it.
        await self.ensure_system_dependencies(environment, ("curl", "bash", "coreutils", "nodejs", "npm"))
        ca = await self._ca_env_and_system_bundle(environment)
        if not self._version:
            raise ValueError("chaos-opencode needs a pinned OpenCode 2.x version")
        package = shlex.quote(f"@opencode/cli@{self._version}")
        with environment.scoped_exec_env(ca):
            await self.exec_as_agent(
                environment,
                command=(
                    "set -euo pipefail; "
                    "if ldd --version 2>&1 | grep -qi musl || [ -f /etc/alpine-release ]; then "
                    "node --version && npm --version; "
                    f"else {nvm_node_install_snippet()}; fi && "
                    f"npm install --prefix {_PREFIX} --no-audit --no-fund {package} && {_BINARY} --version"
                ),
            )

    def _native_config(self) -> dict[str, Any]:
        config: dict[str, Any] = {}
        if self.mcp_servers:
            servers: dict[str, Any] = {}
            for server in self.mcp_servers:
                if server.transport == "stdio":
                    servers[server.name] = {"type": "local", "command": [server.command, *server.args]}
                else:
                    servers[server.name] = {"type": "remote", "url": server.url, "oauth": False}
                # Code Mode (the 2.x default) runs several MCP calls inside one
                # `execute` step and returns what the model's code computed, so
                # a fault cannot be matched to the result the model saw. Direct
                # tools, as in OpenCode 1.x and Pi (D-0038), keep that (D-0066).
                servers[server.name]["codemode"] = False
            config["mcp"] = {"servers": servers}
        if self.model_connection.configured_base_url:
            raise ValueError("chaos-opencode does not route OpenCode 2.x through a base URL")
        config = self._deep_merge(config, copy.deepcopy(self._opencode_config))
        if self._tt_active():
            # A plugin entry must be a directory with a package.json (V-33).
            config["plugins"] = [*(config.get("plugins") or []), f"{REMOTE_ROOT}/{self.HARNESS_DIR}"]
        if self.options.disable_web_search:
            config["policies"] = list(config.get("policies") or []) + [
                {"action": "tool.use", "resource": f"{tool}:*", "effect": "deny"} for tool in ("websearch", "webfetch")
            ]
        return config

    def _build_register_config_command(self) -> str | None:
        content = shlex.quote(json.dumps(self._native_config(), indent=2))
        return f"mkdir -p ~/.config/opencode && printf '%s\\n' {content} > ~/.config/opencode/opencode.json"

    @with_prompt_template
    async def run(self, instruction, environment, context) -> None:
        if not self.model_name or "/" not in self.model_name:
            raise ValueError("Model name must be in the format provider/model_name")
        self._instruction = instruction
        tt = await self._tt_prepare(environment) | await self._ca_env(environment)
        logs = self.environment_logs_dir
        env = {
            **self.model_connection.env,
            **tt,
            "OPENCODE_FAKE_VCS": "git",
            "XDG_DATA_HOME": (logs / "opencode" / "xdg-data").as_posix(),
            "XDG_STATE_HOME": (logs / "opencode" / "xdg-state").as_posix(),
        }
        with environment.scoped_exec_env(tt):
            if command := self._build_register_skills_command():
                await self.exec_as_agent(environment, command=command, env=env)
            await self.exec_as_agent(environment, command=self._build_register_config_command(), env=env)
            model = self.model_name
            if self.options.variant is not None:
                model = f"{model}#{self.options.variant}"
            output = shlex.quote((logs / self._OUTPUT_FILENAME).as_posix())
            await self.exec_as_agent(
                environment,
                command=(
                    f"{_NVM}set -o pipefail; printf '%s' {shlex.quote(instruction)} | "
                    f"{_BINARY} run --standalone --model={shlex.quote(model)} --format=json --thinking --auto "
                    f"{'--continue ' if self._resume else ''}2>&1 | stdbuf -oL tee {output}"
                ),
                env=env,
            )
        if messages := self._error_messages():
            raise NonZeroAgentExitCodeError("OpenCode emitted error event(s): " + "; ".join(messages[:3]))

    def _parse_stdout(self) -> list[dict[str, Any]]:
        return [e for e in super()._parse_stdout() if isinstance(e, dict)]

    def _convert_events_to_trajectory(self, events):
        return super()._convert_events_to_trajectory(_normalize_steps([_observed(e) for e in events]))

    def populate_context_post_run(self, context) -> None:
        super().populate_context_post_run(context)
        self._tt_metadata(context)


def _join_text(parts: list[Any]) -> str:
    out = ""
    for part in parts:
        if not (isinstance(part, dict) and part.get("type") == "text"):
            continue
        if out and not out.endswith("\n"):
            out += "\n"
        out += str(part.get("text", ""))
    return out


def _observed(event: dict[str, Any]) -> dict[str, Any]:
    """Records in `output` the text the model received.

    A failed call, including one an injector hook failed, carries its text in
    `error` (V-06). A completed call keeps only its first text part in
    `output`; a shell call that exits non-zero sends its exit code as a second
    part, kept in `metadata.content` (V-33).
    """
    part = event.get("part")
    state = part.get("state") if isinstance(part, dict) else None
    if not isinstance(state, dict):
        return event
    if state.get("status") == "error" and state.get("output") is None:
        return {**event, "part": {**part, "state": {**state, "output": state.get("error", "")}}}
    meta = state.get("metadata")
    content = meta.get("content") if isinstance(meta, dict) else None
    if state.get("status") == "completed" and isinstance(content, list):
        event = {**event, "part": {**part, "state": {**state, "output": _join_text(content)}}}
    return _codemode_call(event)


def _codemode_call(event: dict[str, Any]) -> dict[str, Any]:
    """Names an `execute` step after the MCP tool it ran.

    OpenCode 2.x offers MCP tools through Code Mode by default: the model
    writes code for `execute`, which calls `tools.<server>.<tool>(...)`, and
    the event lists those calls in `metadata.metadata.toolCalls` (V-33). A
    step with exactly one call is named `<server>_<tool>`, as OpenCode 1.x
    named MCP tools, with that call's input; its observation stays the text
    `execute` returned to the model. A step with several calls keeps `execute`.
    """
    part = event.get("part")
    if not (isinstance(part, dict) and part.get("tool") == "execute"):
        return event
    state = part.get("state") or {}
    inner = (state.get("metadata") or {}).get("metadata")
    calls = inner.get("toolCalls") if isinstance(inner, dict) else None
    if not (isinstance(calls, list) and len(calls) == 1 and isinstance(calls[0], dict)):
        return event
    name = calls[0].get("tool")
    if not (isinstance(name, str) and "." in name):
        return event
    server, _, tool = name.partition(".")
    return {**event, "part": {**part, "tool": f"{server}_{tool}", "state": {**state, "input": calls[0].get("input") or {}}}}


def _normalize_steps(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # OpenCode 2.x can finish its final text without step_finish (Harbor 0.31
    # OpenCodeV2 does the same). No tokens or finish reason are invented.
    out: list[dict[str, Any]] = []
    active = False
    for event in events:
        kind = event.get("type")
        if kind == "step_start":
            if active:
                out.append({"type": "step_finish", "part": {}})
            active = True
        elif kind in ("text", "reasoning", "tool_use") and not active:
            out.append({"type": "step_start", "timestamp": event.get("timestamp")})
            active = True
        elif kind == "step_finish":
            active = False
        out.append(event)
    if active:
        out.append({"type": "step_finish", "part": {}})
    return out
