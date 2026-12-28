import asyncio

from harbor.agents.installed.opencode import OpenCode

from cmca_harbor import ChaosOpenCode


def test_fake_vcs_switch_is_dropped(monkeypatch):
    seen = {}

    async def fake_exec(self, environment, command, env=None, cwd=None, timeout_sec=None):
        seen["env"] = env

    monkeypatch.setattr(OpenCode, "exec_as_agent", fake_exec)
    agent = ChaosOpenCode.__new__(ChaosOpenCode)
    asyncio.run(agent.exec_as_agent(None, "true", env={"OPENCODE_FAKE_VCS": "git", "A": "1"}))
    assert seen["env"] == {"A": "1"}
