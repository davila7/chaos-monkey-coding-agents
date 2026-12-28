import json
import shutil
from pathlib import Path

from harbor.utils.trajectory_validator import validate_trajectory

from cmca_harbor.fx import ARCHIVES, HOOK_TOOLS, ChaosFx, archive_base, journal_events, session_root, session_to_atif, settle_generations
from cmca_harbor.fxh import ChaosFxh

# A real fx 0.0.13 session (openai/gpt-5.4-nano on the free gateway tier, one
# MCP get_ticket call and one shell call), captured on 2026-10-15 for V-09.
SESSION = Path(__file__).parent / "data/fx-session-0.0.13"


def test_session_converts_to_valid_atif():
    traj = session_to_atif(SESSION, version="0.0.13", model="openai/gpt-5.4-nano")
    doc = traj.to_json_dict()
    assert validate_trajectory(doc)
    calls = [c for s in traj.steps for c in (s.tool_calls or [])]
    assert [c.function_name for c in calls] == [
        "mcp_select_tool", "mcp_features", "mcp_features", "capability_search", "mcp_tickets_get_ticket", "shell",
    ]
    ticket = next(c for c in calls if c.function_name == "mcp_tickets_get_ticket")
    assert ticket.arguments == {"id": 211}
    observed = {r.source_call_id: r for s in traj.steps if s.observation for r in s.observation.results}
    assert set(observed) == {c.tool_call_id for c in calls}
    # Full tool output comes from tool-results/, not the truncated preview.
    assert json.loads(observed[ticket.tool_call_id].content)["result"]["content"][0]["text"].startswith('{"id":211')
    assert traj.steps[0].source == "user"
    assert traj.final_metrics.total_prompt_tokens == 49052
    assert traj.final_metrics.total_cost_usd > 0


def test_every_pinned_version_has_both_archives():
    for sums in ARCHIVES.values():
        assert set(sums) == {"x86_64", "aarch64"}
        assert all(len(v) == 64 for v in sums.values())


def test_provider_is_pinned_from_the_model_id(tmp_path):
    from cmca_harbor.fx import ChaosFx

    env = ChaosFx(logs_dir=tmp_path, model_name="anthropic/claude-sonnet-5.5", version="0.0.13").resolve_env_vars()
    assert env["FX_PROVIDER_ORDER"] == "anthropic" and env["FX_PROVIDER_STRICT"] == "1"


def test_pending_generations_are_settled_or_cost_is_withheld(tmp_path):
    import shutil

    from cmca_harbor.fx import settle_usage

    # Shape of a real 2026-10-15 snapshot copied before fx's billing settled.
    snapshot = {"billing": "pending", "total_cost": 0.068602, "cache_read_tokens": 0, "pending": [{"id": "gen_a"}, {"id": "gen_b"}]}
    looked_up = {"gen_a": {"total_cost": 0.0053577, "native_tokens_cached": 14237}, "gen_b": {"total_cost": 0.01, "native_tokens_cached": 100}}
    settled = settle_usage(snapshot, looked_up.get)
    assert abs(settled["total_cost"] - 0.0839597) < 1e-9 and settled["cache_read_tokens"] == 14337
    assert settle_usage(snapshot, lambda _id: None) is None

    session = tmp_path / "s"
    shutil.copytree(SESSION, session)
    (session / "usage-v2.json").write_text(json.dumps({"snapshot": snapshot}))
    usage = {"input_tokens": 132978, "output_tokens": 2362}
    unsettled = session_to_atif(session, version="0.0.13", model="m", usage=usage).final_metrics
    assert unsettled.total_cost_usd is None and unsettled.total_prompt_tokens == 132978
    assert session_to_atif(session, version="0.0.13", model="m", usage=usage, settled=settled).final_metrics.total_cost_usd == settled["total_cost"]


def test_session_without_steps_gives_no_trajectory(tmp_path):
    session = tmp_path / "s"
    session.mkdir()
    (session / "events.jsonl").write_text("")
    assert session_to_atif(session, version="0.0.13", model="m") is None


# A real fx 0.0.21 session (anthropic/claude-sonnet-5.6, the Track S read probe:
# one toolbox search, one toolbox run of get_ticket), captured on 2026-12-27.
SESSION_21 = Path(__file__).parent / "data/fx-session-0.0.21"


def test_journal_session_converts_and_names_the_tool_that_ran():
    traj = session_to_atif(SESSION_21, version="0.0.21", model="anthropic/claude-sonnet-5.6", usage={"input_tokens": 24593, "output_tokens": 191})
    assert validate_trajectory(traj.to_json_dict())
    calls = [c for s in traj.steps for c in (s.tool_calls or [])]
    assert [c.function_name for c in calls] == ["toolbox", "mcp_tickets_get_ticket"]
    assert calls[1].arguments == {"id": 501}
    observed = {r.source_call_id: r for s in traj.steps if s.observation for r in s.observation.results}
    # Full output from blobs/, not the preview.
    assert "cobalt-5521" in observed[calls[1].tool_call_id].content
    assert journal_events(SESSION_21)[1] == [
        "gen_01MAWQ8Y5W51SGMC77J7EQG0RQ", "gen_01MAWQ8ZD86BPW4BFNFBZS6CV2", "gen_01MAWQ90AXT6PCWHNNE531JM0W",
    ]


def test_generations_are_summed_or_cost_is_withheld():
    records = {"a": {"total_cost": 0.5, "native_tokens_cached": 10}, "b": {"total_cost": 0.25, "native_tokens_cached": 5}}
    assert settle_generations(["a", "b"], records.get) == {"total_cost": 0.75, "cache_read_tokens": 15}
    assert settle_generations(["a", "missing"], records.get) is None


def test_session_collected_one_level_high_is_found(tmp_path):
    shutil.copytree(SESSION_21, tmp_path / "outer" / "abc")
    assert session_root(tmp_path / "outer") == tmp_path / "outer" / "abc"


def test_hooks_file_registers_the_injector_only_when_active(tmp_path):
    on = ChaosFx(logs_dir=tmp_path, model_name="anthropic/m", version="0.0.21", attempt_index=0, tt_config_dir="/c", tt_build_dir="/b")
    hooks = on._hooks()["hooks"]
    assert set(hooks) == {"PreToolUse", "PostToolUse", "PostToolUseFailure"}
    for (group,) in hooks.values():
        assert group["matcher"] == HOOK_TOOLS
        assert group["hooks"] == [{"type": "command", "command": "node /opt/tt/fxh/index.cjs", "timeout": 30}]
    assert ChaosFx(logs_dir=tmp_path, model_name="anthropic/m", version="0.0.21")._hooks() is None
    # The fork keeps its commands in settings.json.
    assert ChaosFxh(logs_dir=tmp_path, model_name="anthropic/m", version="0.0.13-h1", attempt_index=0, tt_config_dir="/c", tt_build_dir="/b")._hooks() is None


def test_dev_builds_come_from_their_commit_folder():
    assert archive_base("0.0.21") == "https://releases.fx.sh/v0.0.21"
    assert archive_base("0.0.21-dev.3ffb4c0") == "https://releases.fx.sh/dev/3ffb4c07e7b3d5398905289bcb20983017ec8351"


def test_hooks_turn_on_the_experimental_switch(tmp_path):
    on = ChaosFx(logs_dir=tmp_path, model_name="anthropic/m", version="0.0.21-dev.3ffb4c0", reasoning_effort="medium", attempt_index=0, tt_config_dir="/c", tt_build_dir="/b")
    assert on._settings() == {"effort": "medium", "experimental": {"hooks": True}}
    assert ChaosFx(logs_dir=tmp_path, model_name="anthropic/m", version="0.0.21-dev.3ffb4c0", reasoning_effort="medium")._settings() == {"effort": "medium"}


def test_dev_build_checks_the_binary_and_stable_the_archive():
    import inspect
    src = inspect.getsource(ChaosFx.install)
    assert 'check("$t/fx")' in src and 'check("$t/fx.tgz")' in src
    assert set(ARCHIVES["0.0.21-dev.3ffb4c0"]) == {"x86_64", "aarch64"}
