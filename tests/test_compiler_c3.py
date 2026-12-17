"""Every allowed pair of block values passes c3's own check (`c3 swarm start --dry-run`). Needs a c3 login."""
import itertools
import json
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from c3_scaffold.blocks import BLOCKS, LIST_BLOCKS, ROWS, conflicts
from c3_scaffold.compiler import compile_loop, default_settings
from c3_scaffold.yamlio import dump_all
from helpers import EXAMPLE

pytestmark = pytest.mark.c3

RECENT = Path(__file__).parents[1] / "src" / "c3_scaffold" / "recent.py"
TOUR = EXAMPLE / "problems" / "tour"
NUMBER_VALUES = {"agents": [1, 4], "groups": [1, 2], "stop_after": [None, 9]}


def values(block: str) -> list:
    if block in NUMBER_VALUES:
        return NUMBER_VALUES[block]
    allowed = list(BLOCKS[block])
    if block in LIST_BLOCKS:
        return [list(c) for n in range(len(allowed) + 1) for c in itertools.combinations(allowed, n)]
    return allowed


def loops() -> list[dict]:
    """Each row with every pair of its blocks set to every allowed value, without conflicts or repeated output."""
    seen, found = set(), []
    for name, base in ROWS.items():
        for a, b in itertools.combinations(BLOCKS, 2):
            for va, vb in itertools.product(values(a), values(b)):
                loop = {**base, a: va, b: vb}
                if conflicts(loop):
                    continue
                key = json.dumps(docs_for(loop), sort_keys=True)
                if key not in seen:
                    seen.add(key)
                    found.append(loop)
    return found


def docs_for(loop: dict) -> list[dict]:
    return compile_loop("pairs", loop, default_settings(loop), "starter", parts=["evaluator.yaml"])


def write_folder(folder: Path, docs: list[dict]) -> None:
    folder.mkdir(parents=True)
    (folder / "swarm.yaml").write_text(dump_all(docs), encoding="utf-8")
    shutil.copy(TOUR / "evaluator.yaml", folder / "evaluator.yaml")
    shutil.copy(TOUR / "evaluate.py", folder / "evaluate.py")
    shutil.copytree(TOUR / "starter", folder / "starter")
    if any(d["kind"] == "Function" and d["metadata"]["name"] == "best-recent" for d in docs):
        shutil.copy(RECENT, folder / "recent.py")


def dry_run(folder: Path) -> list[str]:
    """c3's errors for the folder; an empty list when it checks."""
    done = subprocess.run(["c3", "swarm", "start", "swarm.yaml", "--dry-run", "--json"], cwd=folder,
                          capture_output=True, text=True, timeout=300)
    try:
        errors = json.loads(done.stdout).get("errors") or []
    except json.JSONDecodeError:
        errors = [f"no JSON on stdout: {done.stdout[-500:]!r} {done.stderr[-500:]!r}"]
    if done.returncode != 0 and not errors:
        errors = [f"exit {done.returncode}: {done.stderr[-500:]!r}"]
    if done.returncode == 0 and errors:
        errors = [f"exit 0 with errors: {e}" for e in errors]
    return [str(e) for e in errors]


def test_every_allowed_pair_passes_the_dry_run(tmp_path):
    # The check must be able to fail: a Role whose initial state does not exist is reported as bad.
    bad = docs_for(ROWS["karpathy"])
    bad[0]["spec"]["initial"] = "nowhere"
    write_folder(tmp_path / "bad", bad)
    assert dry_run(tmp_path / "bad") != []
    good = docs_for(ROWS["karpathy"])
    write_folder(tmp_path / "good", good)
    assert dry_run(tmp_path / "good") == []

    cases = loops()
    print(f"\n{len(cases)} combinations")
    assert len(cases) > 100
    folders = []
    for i, loop in enumerate(cases):
        write_folder(tmp_path / f"c{i}", docs_for(loop))
        folders.append(tmp_path / f"c{i}")
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(dry_run, folders))
    failures = [(loop, errors) for loop, errors in zip(cases, results) if errors]
    for loop, errors in failures:
        print(json.dumps(loop), errors)
    print(f"{len(cases) - len(failures)} of {len(cases)} combinations pass")
    assert failures == []
