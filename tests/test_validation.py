"""experiment.yaml is validated when it is loaded: the problem fields that later code trusts, the settings, and the
fields that every experiment of a framework must have. A bad value exits 2 with one line and changes nothing."""
from pathlib import Path

import pytest
import yaml

from c3_scaffold.adapters.common import overlay
from c3_scaffold.blocks import BLOCKS, ROWS
from c3_scaffold.cli import main
from c3_scaffold.compiler import default_settings
from c3_scaffold.model import HEADER, SETTINGS, ExperimentError, load

FIXTURES = Path(__file__).parent / "fixtures" / "repos"
IMAGE_REPO = "c3-scaffold-test"
SCAFFOLDS = {
    "openevolve": [str(FIXTURES / "openevolve"), "--task", "examples/circle_packing", "--config", "config_phase_1.yaml"],
    "karpathy": [str(FIXTURES / "karpathy_autoresearch")],
    "coral": [str(FIXTURES / "coral"), "--task", "examples/circle_packing"],
}


def snapshot(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.fixture(scope="module")
def scaffolded(tmp_path_factory) -> dict[str, Path]:
    """One folder per framework, scaffolded once; tests edit copies of them."""
    out = {}
    for name, args in SCAFFOLDS.items():
        folder = tmp_path_factory.mktemp(name) / "out"
        assert main([*args, "-o", str(folder), "--image-repo", IMAGE_REPO]) == 0
        out[name] = folder
    return out


def copy(scaffolded: dict[str, Path], name: str, tmp_path: Path) -> Path:
    import shutil
    out = tmp_path / name
    shutil.copytree(scaffolded[name], out)
    return out


def edit(out: Path, change) -> None:
    """Apply `change` to experiment.yaml as plain data and write it back with our header."""
    doc = yaml.safe_load((out / "experiment.yaml").read_text(encoding="utf-8"))
    change(doc)
    (out / "experiment.yaml").write_text(HEADER + yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")


def refused(out: Path, capsys, *words: str) -> str:
    """compile exits 2 with one line that holds every word, and changes nothing."""
    before = snapshot(out)
    capsys.readouterr()
    assert main(["compile", str(out)]) == 2
    err = capsys.readouterr().err.strip()
    assert len(err.splitlines()) == 1 and "Traceback" not in err, err
    for word in words:
        assert word in err, err
    assert snapshot(out) == before
    return err


# --- Every folder the tool writes still loads and compiles ---------------------------------------------------------

@pytest.mark.parametrize("name", list(SCAFFOLDS))
def test_every_scaffolded_folder_loads_and_compiles(scaffolded, tmp_path, name):
    out = copy(scaffolded, name, tmp_path)
    load(out / "experiment.yaml")
    assert main(["compile", str(out)]) == 0


@pytest.mark.parametrize("name", list(SCAFFOLDS))
def test_every_scaffolded_folder_without_image_repo_loads_and_compiles(tmp_path, name):
    out = tmp_path / "out"
    code = main([*SCAFFOLDS[name], "-o", str(out)])
    assert code in (0, 3)
    load(out / "experiment.yaml")
    assert main(["compile", str(out)]) == code


def test_the_settings_table_names_every_setting_the_compiler_has():
    for row in ROWS.values():
        assert set(SETTINGS) == set(default_settings(row))


# --- Problem fields ------------------------------------------------------------------------------------------------

BAD_PROBLEM = [
    ("editable", []), ("editable", "train.py"), ("editable", ["../train.py"]), ("editable", ["/etc/passwd"]),
    ("editable", [3]), ("editable", ["."]), ("editable", [""]), ("editable", ["a/../../b"]), ("editable", None),
    ("submit", ""), ("submit", "../x"), ("submit", "/abs"), ("submit", ["train.py"]), ("submit", None),
    ("dependencies", "numpy"), ("dependencies", ["numpy\nRUN curl x"]), ("dependencies", [3]),
    ("dependencies", ["num\x00py"]), ("dependencies", [""]), ("dependencies", None),
    ("metric", ""), ("metric", None), ("metric", 3), ("metric", "   "),
    ("run_command", ""), ("run_command", ["uv", "run"]),
]


@pytest.mark.parametrize("name,value", BAD_PROBLEM)
def test_a_bad_problem_value_is_refused_with_its_name(scaffolded, tmp_path, capsys, name, value):
    out = copy(scaffolded, "karpathy", tmp_path)
    edit(out, lambda doc: doc["problem"][name].update(value=value, status="read"))
    refused(out, capsys, f"problem.{name}", "allowed")


@pytest.mark.parametrize("framework,name", [("openevolve", "evaluator"), ("coral", "evaluator")])
def test_an_empty_evaluator_is_refused(scaffolded, tmp_path, capsys, framework, name):
    out = copy(scaffolded, framework, tmp_path)
    edit(out, lambda doc: doc["problem"][name].update(value="", status="read"))
    refused(out, capsys, f"problem.{name}")


@pytest.mark.parametrize("name,value", [
    ("editable", ["train.py"]), ("editable", ["train.py", "sub/model.py"]), ("submit", "train.py"),
    ("dependencies", []), ("dependencies", ["numpy>=1.26", "torch==2.9.1"]), ("metric", "val_bpb"),
])
def test_a_good_problem_value_loads(scaffolded, tmp_path, name, value):
    out = copy(scaffolded, "karpathy", tmp_path)
    edit(out, lambda doc: doc["problem"][name].update(value=value, status="read"))
    assert load(out / "experiment.yaml").problem[name].value == value


@pytest.mark.parametrize("name", ["editable", "submit", "dependencies", "metric", "run_command"])
def test_an_unresolved_problem_field_may_hold_anything(scaffolded, tmp_path, name):
    out = copy(scaffolded, "karpathy", tmp_path)
    edit(out, lambda doc: doc["problem"][name].update(value="anything", status="unresolved"))
    assert load(out / "experiment.yaml").problem[name].status == "unresolved"


# --- Required fields -----------------------------------------------------------------------------------------------

REQUIRED = {
    "openevolve": ["editable", "submit", "evaluator", "metric", "direction", "timeout_seconds", "instructions",
                   "dependencies", "private"],
    "karpathy": ["editable", "submit", "run_command", "metric", "direction", "timeout_seconds", "instructions",
                 "dependencies"],
    "coral": ["editable", "submit", "evaluator", "metric", "direction", "timeout_seconds", "instructions",
              "dependencies", "private", "workspace", "private_applied", "grader_args", "task_name"],
}


@pytest.mark.parametrize("framework,name", [(f, n) for f, names in REQUIRED.items() for n in names])
def test_a_removed_problem_field_is_refused(scaffolded, tmp_path, capsys, framework, name):
    out = copy(scaffolded, framework, tmp_path)
    edit(out, lambda doc: doc["problem"].pop(name))
    refused(out, capsys, f"problem.{name}", "missing")


@pytest.mark.parametrize("block", list(BLOCKS))
def test_a_removed_loop_block_is_refused(scaffolded, tmp_path, capsys, block):
    out = copy(scaffolded, "openevolve", tmp_path)
    edit(out, lambda doc: doc["loop"].pop(block))
    refused(out, capsys, f"loop.{block}", "missing")


@pytest.mark.parametrize("setting", list(SETTINGS))
def test_a_removed_setting_is_refused(scaffolded, tmp_path, capsys, setting):
    out = copy(scaffolded, "coral", tmp_path)
    edit(out, lambda doc: doc["settings"].pop(setting))
    refused(out, capsys, f"settings.{setting}", "missing")


def test_an_unknown_setting_is_refused(scaffolded, tmp_path, capsys):
    out = copy(scaffolded, "openevolve", tmp_path)
    edit(out, lambda doc: doc["settings"].update(usdd={"value": 50, "status": "read"}))
    refused(out, capsys, "settings.usdd", "usd")


def test_a_removed_timeout_no_longer_compiles_as_settled(scaffolded, tmp_path, capsys):
    """The reviewer's probe: without problem.timeout_seconds, compile said "Every field is settled" and check then
    raised TypeError."""
    out = copy(scaffolded, "openevolve", tmp_path)
    edit(out, lambda doc: doc["problem"].pop("timeout_seconds"))
    refused(out, capsys, "problem.timeout_seconds")
    from c3_scaffold.check import check
    with pytest.raises(ExperimentError, match="problem.timeout_seconds"):
        check(out, local=True)


# --- Settings ------------------------------------------------------------------------------------------------------

BAD_SETTINGS = [
    ("usd", "lots"), ("usd", -3), ("usd", 0), ("usd", True), ("usd", None), ("usd", float("inf")),
    ("minutes", 0), ("minutes", 1.5), ("minutes", True), ("minutes", "30"),
    ("turn_minutes", [1, 2]), ("turn_minutes", 0), ("reflect_minutes", 0),
    ("model", None), ("model", ""), ("model", 3), ("working_prompt", ""), ("reflecting_prompt", None),
    ("exploit", 1.5), ("exploit", -0.1), ("exploit", True), ("exploit", "0.7"),
    ("inspirations", -1), ("inspirations", 1.0), ("inspirations", False),
    ("bins", None), ("bins", 0), ("every", 0), ("window", 0), ("movers", 0), ("pivot_after", 0), ("tidy_every", 0),
]


@pytest.mark.parametrize("name,value", BAD_SETTINGS)
def test_a_bad_setting_is_refused_with_its_name(scaffolded, tmp_path, capsys, name, value):
    out = copy(scaffolded, "coral", tmp_path)
    edit(out, lambda doc: doc["settings"][name].update(value=value, status="read"))
    refused(out, capsys, f"settings.{name}", "allowed")


@pytest.mark.parametrize("name,value", [
    ("usd", 0.5), ("usd", 50), ("minutes", 1), ("exploit", 0), ("exploit", 1), ("exploit", 0.25),
    ("inspirations", 0), ("inspirations", 3), ("bins", 1), ("model", "x/y"),
])
def test_a_good_setting_loads(scaffolded, tmp_path, name, value):
    out = copy(scaffolded, "coral", tmp_path)
    edit(out, lambda doc: doc["settings"][name].update(value=value, status="read"))
    assert load(out / "experiment.yaml").settings[name].value == value
    assert main(["compile", str(out)]) == 0


# --- The judge's own check -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("editable", [[], "train.py", None, ("train.py",)])
def test_overlay_refuses_an_editable_that_is_not_a_non_empty_list(tmp_path, editable):
    (tmp_path / "original").mkdir()
    (tmp_path / "original" / "train.py").write_text("x = 1\n")
    (tmp_path / "version").mkdir()
    (tmp_path / "version" / "train.py").write_text("x = 2\n")
    why = overlay(str(tmp_path / "version"), str(tmp_path / "original"), editable, str(tmp_path / "into"))
    assert why is not None and "editable" in why
    assert not (tmp_path / "into").exists()
