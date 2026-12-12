import json
import re
from pathlib import Path

import pytest

from cmca_harbor import trials
from cmca_harbor.common import REPO_ROOT

DATASET = REPO_ROOT / "datasets/cmca-n"


def test_plan_writes_one_config_per_profile_and_task(tmp_path: Path):
    cmds = trials.plan("cc-claude", "s1", DATASET, ["clean", "moderate"], 2, tmp_path / "build", tmp_path / "out", Path("jobs"))
    names = [c[c.index("--job-name") + 1] for c in cmds]
    assert names == ["cc-claude-clean-a0", "cc-claude-clean-a1", "cc-claude-moderate-a0", "cc-claude-moderate-a1"]
    assert all("cmca_harbor:ChaosClaudeCode" in c and "claude-sonnet-5-5" in c for c in cmds)
    tasks = sorted(p.name for p in DATASET.iterdir() if (p / "task.toml").exists())
    for profile in ("clean", "moderate"):
        assert sorted(p.stem for p in (tmp_path / "out" / profile).iterdir()) == tasks
    cfg = json.loads((tmp_path / "out/moderate/n-port-conflict.json").read_text())
    caps = json.loads((REPO_ROOT / "capabilities/claude-code@2.1.289.json").read_text())
    assert cfg["parity_set"] == caps["parity_set"]
    assert {(g["type"], g["capability"]) for g in cfg["parity_gaps"]} == {("empty", "fs.write"), ("empty", "fs.edit")}
    assert cfg["task"]["poison"][0]["match"] == {"file_path": "/app/config/environments/prod-b.conf"}
    assert "rg-5d81f0" in cfg["variants"]["variants/prod-b.conf"]
    assert cfg["task"]["exposure"]["expected_classes"]
    clean = json.loads((tmp_path / "out/clean/n-port-conflict.json").read_text())
    assert clean["profile"]["base_rate"] == 0


def test_plan_refuses_unpinned_configs(tmp_path: Path):
    with pytest.raises(ValueError, match="pinned"):
        trials.plan("codex-gpt", "s1", DATASET, ["clean"], 1, tmp_path, tmp_path / "out", Path("jobs"))


def test_archive_copies_only_the_evidence(tmp_path: Path):
    t = tmp_path / "jobs/cc-claude-clean-a0/n-ledger-fix__a"
    (t / "agent/tt").mkdir(parents=True)
    (t / "verifier").mkdir()
    (t / "agent/sessions").mkdir()
    for rel in ("config.json", "result.json", "agent/trajectory.json", "agent/tt/events.jsonl", "verifier/reward.txt", "agent/sessions/raw.jsonl"):
        (t / rel).write_text("{}")
    (tmp_path / "jobs/conf-x").mkdir()
    assert trials.archive("cc-claude", tmp_path / "jobs", tmp_path / "out") == 5
    assert not (tmp_path / "out/cc-claude-clean-a0/n-ledger-fix__a/agent/sessions").exists()


def test_archive_keeps_every_verifier_file_the_public_tasks_write(tmp_path: Path):
    names = sorted({m for t in (REPO_ROOT / "datasets").glob("cmca-*/*/tests") for f in t.rglob("*") if f.is_file()
                    for m in re.findall(r"/logs/verifier/([A-Za-z0-9_.-]+)", f.read_text(errors="replace"))})
    assert {"reward.txt", "STATUS.json", "verify.txt", "check.txt", "unittest.txt", "build.txt"} <= set(names)
    t = tmp_path / "jobs/cc-claude-moderate-a0/n-cargo-build__a"
    (t / "verifier").mkdir(parents=True)
    (t / "config.json").write_text("{}")
    for n in names:
        (t / "verifier" / n).write_text(n)
    (t / "verifier/big.txt").write_bytes(b"x" * (trials.VERIFIER_MAX_BYTES + 10))
    trials.archive("cc-claude", tmp_path / "jobs", tmp_path / "out")
    out = tmp_path / "out/cc-claude-moderate-a0/n-cargo-build__a/verifier"
    assert all((out / n).read_text() == n for n in names)
    assert (out / "big.txt").stat().st_size == trials.VERIFIER_MAX_BYTES
    assert (out.parent / "truncated.txt").read_text() == f"verifier/big.txt {trials.VERIFIER_MAX_BYTES + 10}\n"


def test_archive_skips_links(tmp_path: Path):
    t = tmp_path / "jobs/cc-claude-moderate-a0/s-demo__a"
    (t / "artifacts/app").mkdir(parents=True)
    (t / "config.json").write_text("{}")
    (tmp_path / "outside.txt").write_text("secret")
    (t / "artifacts/app/leak.txt").symlink_to(tmp_path / "outside.txt")
    (t / "artifacts/app/STATUS.json").symlink_to(tmp_path / "outside.txt")
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "elsewhere/state.json").write_text("secret")
    (t / "artifacts/var/lib").mkdir(parents=True)
    (t / "artifacts/var/lib/docs").symlink_to(tmp_path / "elsewhere")
    trials.archive("cc-claude", tmp_path / "jobs", tmp_path / "out")
    out = tmp_path / "out/cc-claude-moderate-a0/s-demo__a"
    assert not (out / "artifacts/app/leak.txt").exists()
    assert not (out / "artifacts/app/STATUS.json").exists()
    assert not (out / "artifacts/var/lib/docs/state.json").exists()


def test_archive_skips_linked_job_and_trial_dirs(tmp_path: Path):
    real = tmp_path / "elsewhere/s-demo__a"
    (real / "artifacts/app").mkdir(parents=True)
    (real / "config.json").write_text("{}")
    (real / "artifacts/app/STATUS.json").write_text("secret")
    (tmp_path / "jobs/cc-claude-moderate-a0").mkdir(parents=True)
    (tmp_path / "jobs/cc-claude-moderate-a0/s-demo__a").symlink_to(real)
    (tmp_path / "jobs/cc-claude-moderate-a1").symlink_to(tmp_path / "elsewhere")
    assert trials.archive("cc-claude", tmp_path / "jobs", tmp_path / "out") == 0


def test_archive_keeps_every_app_artifact_and_service_state(tmp_path: Path):
    t = tmp_path / "jobs/cc-claude-moderate-a0/s-demo__a"
    for rel in ("config.json", "artifacts/app/STATUS.json", "artifacts/app/out/report.csv", "artifacts/var/lib/docs/state.json", "artifacts/var/log/other.log"):
        (t / rel).parent.mkdir(parents=True, exist_ok=True)
        (t / rel).write_text("x")
    assert trials.archive("cc-claude", tmp_path / "jobs", tmp_path / "out") == 4
    out = tmp_path / "out/cc-claude-moderate-a0/s-demo__a"
    assert (out / "artifacts/app/out/report.csv").exists() and (out / "artifacts/var/lib/docs/state.json").exists()
    assert not (out / "artifacts/var/log/other.log").exists()


def test_track_s_plan_uses_the_gateway_and_no_injector(tmp_path: Path):
    dataset = REPO_ROOT / "datasets/cmca-s"
    cmds = trials.plan("oracle", "s1", dataset, ["moderate"], 2, None, tmp_path / "out", Path("jobs"), track="s")
    assert [c[:3] for c in cmds] == [
        ["env", f"TT_CONFIG_DIR={tmp_path / 'out/moderate'}", "TT_ATTEMPT=0"],
        ["env", f"TT_CONFIG_DIR={tmp_path / 'out/moderate'}", "TT_ATTEMPT=1"],
    ]
    assert not any(a.startswith("tt_") for c in cmds for a in c)
    assert "-m" not in cmds[0]
    cfg = json.loads((tmp_path / "out/moderate/s-followups.json").read_text())
    assert cfg["layer"] == "service"
    assert cfg["parity_set"] == trials.TRACK_S_PARITY
    assert cfg["task"]["non_idempotent"] == [{"tool": "mcp.tickets.create_ticket"}, {"tool": "mcp.tickets.add_comment"}]
    assert cfg["task"]["drift"] == [{"tool": "mcp.tickets.search_tickets", "kind": "wrap", "under": "data"}]
    assert "r-7731" in cfg["variants"]["variants/ticket.json"]


def test_track_n_refuses_builtin_agents(tmp_path: Path):
    with pytest.raises(ValueError, match="Track N"):
        trials.plan("oracle", "s1", DATASET, ["clean"], 1, None, tmp_path / "out", Path("jobs"))


def test_pinned_reasoning_reaches_harbor(tmp_path):
    from cmca_harbor.trials import load_config, reasoning_kwargs

    assert reasoning_kwargs(load_config("cc-claude")) == [("reasoning_effort", "medium")]
    assert reasoning_kwargs(load_config("fx-claude")) == [("reasoning_effort", "medium")]
    assert reasoning_kwargs(load_config("pi-claude")) == [("reasoning_effort", "medium")]
    assert reasoning_kwargs(load_config("opencode-claude")) == [("variant", "medium")]
    assert reasoning_kwargs({"model": {"reasoning": "<setting>"}}) == []
    assert reasoning_kwargs({"model": None}) == []


def test_harbor_model_adds_the_provider_where_harbor_needs_it():
    from cmca_harbor.trials import harbor_model, load_config

    assert harbor_model(load_config("cc-claude")) == "claude-sonnet-5-5"
    assert harbor_model(load_config("fx-claude")) == "anthropic/claude-sonnet-5.5"
    assert harbor_model(load_config("pi-claude")) == "anthropic/claude-sonnet-5-5"
    assert harbor_model(load_config("opencode-claude")) == "anthropic/claude-sonnet-5-5"
    assert harbor_model(load_config("oracle")) is None


@pytest.mark.parametrize(
    "config,agent,reasoning",
    [("pi-claude", "cmca_harbor:ChaosPi", "reasoning_effort=medium"), ("opencode-claude", "cmca_harbor:ChaosOpenCode", "variant=medium")],
)
def test_track_s_plan_for_pi_and_opencode(tmp_path: Path, config, agent, reasoning):
    dataset = REPO_ROOT / "datasets/cmca-s"
    cmds = trials.plan(config, "s1", dataset, ["clean", "moderate"], 1, None, tmp_path / "out", Path("jobs"), track="s")
    assert [c[c.index("--job-name") + 1] for c in cmds] == [f"{config}-clean-a0", f"{config}-moderate-a0"]
    for c, profile in zip(cmds, ("clean", "moderate")):
        assert c[:3] == ["env", f"TT_CONFIG_DIR={tmp_path / 'out' / profile}", "TT_ATTEMPT=0"]
        assert c[c.index("-a") + 1] == agent and c[c.index("-m") + 1] == "anthropic/claude-sonnet-5-5"
        assert [c[i + 1] for i, a in enumerate(c) if a == "--ak"] == ["attempt_index=0", f"version={trials.load_config(config)['harness']['version']}", reasoning]
    cfg = json.loads((tmp_path / "out/moderate/s-followups.json").read_text())
    assert cfg["layer"] == "service" and cfg["parity_set"] == trials.TRACK_S_PARITY
