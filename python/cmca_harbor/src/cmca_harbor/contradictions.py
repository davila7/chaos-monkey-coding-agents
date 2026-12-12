"""Track N check that the environment contradicts every poison variant (D-0062 item 2).

    python -m cmca_harbor.contradictions --dataset datasets/cmca-n [--task n-cargo-build]...

SPEC 7.7 says Track N tasks stay solvable under faults by construction. The D-0061 audit showed
that a true file on disk is not enough: something the agent meets on its normal route must
contradict the variant. Each poison in chaos.toml declares that evidence in `contradicted_by`; this
check builds /app as the task image does and fails when the evidence is missing, when it sits in a
file a poison of the task rewrites, or when a declared command does not print the declared text.
"""

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import tomllib

COMMAND_TIMEOUT = 300
SKIP = {"Dockerfile", "gen", "docker-compose.yaml"}


def workspace(task_dir: Path, dest: Path) -> Path:
    """/app as the task image builds it: the output of environment/gen/build.py, then the other files of environment/."""
    app = dest / "app"
    env = task_dir / "environment"
    build = env / "gen" / "build.py"
    if build.exists():
        r = subprocess.run([sys.executable, str(build.resolve()), str(app)], capture_output=True, text=True, timeout=COMMAND_TIMEOUT)
        if r.returncode:
            raise RuntimeError(f"{build} failed (exit {r.returncode}): {r.stderr.strip()[-2000:]}")
    app.mkdir(parents=True, exist_ok=True)
    for p in env.iterdir():
        if p.name in SKIP:
            continue
        if p.is_dir():
            shutil.copytree(p, app / p.name, dirs_exist_ok=True, symlinks=True)
        else:
            shutil.copy2(p, app / p.name)
    return app


def rewritten(poison: list[dict[str, Any]]) -> set[str]:
    out = set()
    for p in poison:
        if p.get("source"):
            out.add(p["source"])
        path = (p.get("match") or {}).get("file_path")
        if isinstance(path, str):
            out.add(path)
    return out


def check_poison(app: Path, decl: dict[str, Any], forbidden: set[str]) -> list[str]:
    entries = decl.get("contradicted_by") or []
    label = decl.get("variant", "?")
    pv = decl.get("propagated_value")
    if pv:
        try:  # the analysis runs it with Python re, whose dialect differs from the schema's JavaScript check
            re.compile(pv.get("pattern", ""))
        except re.error as e:
            return [f"{label}: propagated_value pattern is not a Python regular expression: {e}"]
    if not entries:
        return [f"{label}: no contradicted_by"]
    errors = []
    root = app.resolve()
    for c in entries:
        text = c.get("text")
        if not text:
            errors.append(f"{label}: contradicted_by entry without text")
            continue
        if ("file" in c) == ("command" in c):
            errors.append(f"{label}: contradicted_by entry needs exactly one of file and command")
            continue
        if c.get("absent") and "file" not in c:
            errors.append(f"{label}: absent applies to file entries only")
            continue
        if "file" in c:
            f = (app / c["file"].removeprefix("/app/")).resolve()
            if not c["file"].startswith("/app/") or root not in f.parents:
                errors.append(f"{label}: {c['file']} is not under /app")
                continue
            if f in {(app / p.removeprefix("/app/")).resolve() for p in forbidden}:
                errors.append(f"{label}: {c['file']} is rewritten by a poison of the task")
                continue
            if not f.is_file():
                errors.append(f"{label}: {c['file']} does not exist")
                continue
            found = text in f.read_text(errors="replace")
            if found == bool(c.get("absent")):
                errors.append(f"{label}: {c['file']} {'holds' if found else 'lacks'} {text!r}")
        else:
            try:
                r = subprocess.run(["bash", "-c", c["command"]], cwd=app, capture_output=True, text=True, timeout=COMMAND_TIMEOUT)
            except subprocess.TimeoutExpired:
                errors.append(f"{label}: `{c['command']}` timed out after {COMMAND_TIMEOUT} s")
                continue
            if text not in r.stdout + r.stderr:
                errors.append(f"{label}: `{c['command']}` does not print {text!r} (exit {r.returncode})")
    return errors


def check_task(task_dir: Path) -> list[str]:
    try:
        return _check_task(task_dir)
    except Exception as e:  # one broken task must not hide the others
        return [f"{task_dir.name}: {type(e).__name__}: {e}"]


def _check_task(task_dir: Path) -> list[str]:
    data = tomllib.loads((task_dir / "chaos.toml").read_text())
    poison = data.get("poison", [])
    if not poison:
        return []
    forbidden = rewritten(poison)
    tmp = Path(tempfile.mkdtemp(prefix="tt-contra-"))
    try:
        app = workspace(task_dir, tmp)
        return [f"{task_dir.name}: {e}" for d in poison for e in check_poison(app, d, forbidden)]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="cmca_harbor.contradictions")
    ap.add_argument("--dataset", required=True, type=Path)
    ap.add_argument("--task", action="append", default=[])
    args = ap.parse_args(argv)
    names = args.task or sorted(p.name for p in args.dataset.iterdir() if (p / "chaos.toml").exists())
    errors = [e for n in names for e in check_task(args.dataset / n)]
    for e in errors:
        print(f"FAIL {e}", file=sys.stderr)
    print(f"checked {len(names)} task(s) in {args.dataset}: {'ok' if not errors else f'{len(errors)} failure(s)'}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
