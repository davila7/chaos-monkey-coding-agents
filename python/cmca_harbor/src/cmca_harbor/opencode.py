from harbor.agents.installed.opencode import OpenCode, OpenCodeOptions

from cmca_harbor.common import REMOTE_ROOT, TtAgentMixin, TtOptions


class ChaosOpenCodeOptions(OpenCodeOptions, TtOptions):
    pass


class ChaosOpenCode(TtAgentMixin, OpenCode):
    """Harbor's OpenCode agent with the plugin added to the written opencode.json."""

    options_model = ChaosOpenCodeOptions
    HARNESS_DIR = "oc"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self._tt_active():
            plugins = list(self._opencode_config.get("plugin", []))
            plugins.append(f"file://{REMOTE_ROOT}/{self.HARNESS_DIR}/index.js")
            self._opencode_config = {**self._opencode_config, "plugin": plugins}

    @staticmethod
    def name() -> str:
        return "chaos-opencode"

    async def install(self, environment) -> None:
        # The system bundle must exist before the CA is appended to it.
        await self.ensure_system_dependencies(environment, ("curl", "bash", "coreutils", "nodejs", "npm"))
        ca = await self._ca_env_and_system_bundle(environment)
        with environment.scoped_exec_env(ca):
            await super().install(environment)

    async def run(self, instruction, environment, context) -> None:
        env = await self._tt_prepare(environment) | await self._ca_env(environment)
        with environment.scoped_exec_env(env):
            await super().run(instruction, environment, context)

    async def exec_as_agent(self, environment, command, env=None, cwd=None, timeout_sec=None):
        # Harbor sets OPENCODE_FAKE_VCS=git, a test-only switch. OpenCode 1.19.6
        # exits 1 with EPIPE after any built-in tool call while it is set (V-32, D-0065).
        if env and "OPENCODE_FAKE_VCS" in env:
            env = {k: v for k, v in env.items() if k != "OPENCODE_FAKE_VCS"}
        return await super().exec_as_agent(environment, command, env=env, cwd=cwd, timeout_sec=timeout_sec)

    def _convert_events_to_trajectory(self, events):
        # Harbor records a tool part's `output` only. A failed call, including
        # one an injector hook failed, carries its text in `error` (V-06).
        return super()._convert_events_to_trajectory([_error_as_output(e) for e in events])

    def populate_context_post_run(self, context) -> None:
        super().populate_context_post_run(context)
        self._tt_metadata(context)


def _error_as_output(event):
    part = event.get("part")
    state = part.get("state") if isinstance(part, dict) else None
    if not (isinstance(state, dict) and state.get("status") == "error" and state.get("output") is None):
        return event
    return {**event, "part": {**part, "state": {**state, "output": state.get("error", "")}}}
