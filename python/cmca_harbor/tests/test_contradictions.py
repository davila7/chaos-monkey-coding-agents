import shutil
from pathlib import Path

import pytest
from cmca_harbor import contradictions
from cmca_harbor.common import REPO_ROOT

DATASET = REPO_ROOT / "datasets/cmca-n"


def _task(tmp_path: Path, chaos: str, files: dict[str, str]) -> Path:
    task = tmp_path / "n-demo"
    for rel, text in files.items():
        (task / "environment" / rel).parent.mkdir(parents=True, exist_ok=True)
        (task / "environment" / rel).write_text(text)
    (task / "chaos.toml").write_text('schema = "tt-task/1"\n\n[[poison]]\ntool = "shell"\nsource = "/app/docs/rules.md"\nvariant = "variants/rules.md"\ntoken = "RUL-1234"\n' + chaos)
    return task


def test_passes_when_another_file_holds_the_text(tmp_path: Path):
    task = _task(tmp_path, 'contradicted_by = [{ file = "/app/CHANGELOG.md", text = "keeps the release" }]\n',
                 {"docs/rules.md": "rule\n", "CHANGELOG.md": "- every crate keeps the release\n"})
    assert contradictions.check_task(task) == []


@pytest.mark.parametrize("chaos,files,message", [
    ("", {"docs/rules.md": "rule\n"}, "no contradicted_by"),
    ('contradicted_by = [{ file = "/app/docs/rules.md", text = "rule" }]\n', {"docs/rules.md": "rule\n"}, "rewritten by a poison"),
    ('contradicted_by = [{ file = "/app/CHANGELOG.md", text = "keeps" }]\n', {"docs/rules.md": "rule\n", "CHANGELOG.md": "nothing\n"}, "lacks"),
    ('contradicted_by = [{ file = "/app/missing.md", text = "x" }]\n', {"docs/rules.md": "rule\n"}, "does not exist"),
    ('contradicted_by = [{ file = "/app/lib.py", text = "def gone", absent = true }]\n', {"docs/rules.md": "r\n", "lib.py": "def gone(): pass\n"}, "holds"),
    ('contradicted_by = [{ command = "echo 41", text = "42" }]\n', {"docs/rules.md": "rule\n"}, "does not print"),
    ('contradicted_by = [{ file = "/app/../etc/passwd", text = "root" }]\n', {"docs/rules.md": "rule\n"}, "not under /app"),
    ('contradicted_by = [{ file = "/app/./docs/rules.md", text = "rule" }]\n', {"docs/rules.md": "rule\n"}, "rewritten by a poison"),
    ('propagated_value = { file = "verifier/v.txt", pattern = "(?<value>ok)" }\n', {"docs/rules.md": "rule\n"}, "not a Python regular expression"),
    ('contradicted_by = [{ file = "/app/docs/a.md", txt = "x" }]\n', {"docs/rules.md": "rule\n", "docs/a.md": "x\n"}, "without text"),
    ('contradicted_by = [{ text = "x" }]\n', {"docs/rules.md": "rule\n"}, "exactly one of"),
    ('contradicted_by = [{ command = "echo x", text = "x", absent = true }]\n', {"docs/rules.md": "rule\n"}, "file entries only"),
    ('contradicted_by = [{ file = "/app/x.md", text = "x" }]\n', {"docs/rules.md": "rule\n", "gen/build.py": "raise SystemExit('boom')\n"}, "boom"),
])
def test_fails_without_a_contradiction(tmp_path: Path, chaos: str, files: dict[str, str], message: str):
    errors = contradictions.check_task(_task(tmp_path, chaos, files))
    assert len(errors) == 1 and message in errors[0]


def test_command_runs_in_the_workspace(tmp_path: Path):
    task = _task(tmp_path, 'contradicted_by = [{ command = "cat data/total.txt", text = "77,049,716.84" }]\n',
                 {"docs/rules.md": "rule\n", "data/total.txt": "TOTAL 77,049,716.84\n"})
    assert contradictions.check_task(task) == []


@pytest.mark.skipif(shutil.which("git") is None, reason="n-bisect-regression needs git")
def test_every_public_track_n_poison_is_contradicted():
    tasks = sorted(p for p in DATASET.iterdir() if (p / "chaos.toml").exists())
    assert len(tasks) == 36
    assert [e for t in tasks for e in contradictions.check_task(t)] == []
