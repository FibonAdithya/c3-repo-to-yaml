from pathlib import Path

import pytest
import yaml

from c3_scaffold.blocks import ROWS
from c3_scaffold.compiler import default_settings
from c3_scaffold.model import Experiment, ExperimentError, Field, load, save


def make(loop=None):
    return Experiment(
        name="demo", framework="karpathy",
        source={"repo": "https://example.com/r", "commit": "abc", "task": "train.py"},
        problem={
            "metric": Field(None, "unresolved", why="two candidates", candidates=["val_bpb", "loss"]),
            "timeout_seconds": Field(60, "read", source="run.py:3"),
            "instructions": Field("", "default"),
            "image": Field(None, "unresolved", why="no Dockerfile"),
            "editable": Field(["train.py"], "read", source="program.md:10"),
            "submit": Field("train.py", "read", source="program.md:10"),
            "run_command": Field("uv run train.py", "read", source="program.md:12"),
            "direction": Field(None, "unresolved", why="the metric is unresolved"),
            "dependencies": Field([], "inferred"),
        },
        loop={k: Field(v, "default") for k, v in (loop or ROWS["karpathy"]).items()},
        settings={**{k: Field(v, "default") for k, v in default_settings(loop or ROWS["karpathy"]).items()},
                  "exploit": Field(0, "read")},
        dropped=[{"name": "temperature", "value": 0.7, "why": "no c3 equivalent"}],
    )


def write(tmp_path, data):
    p = tmp_path / "experiment.yaml"
    p.write_text(yaml.safe_dump(data, sort_keys=False))
    return p


def good_data(tmp_path):
    p = tmp_path / "experiment.yaml"
    save(make(), p)
    return p, yaml.safe_load(p.read_text())


def test_round_trip_keeps_status_and_source(tmp_path):
    e = make()
    p = tmp_path / "experiment.yaml"
    save(e, p)
    back = load(p)
    assert back == e
    assert back.settings["exploit"].value == 0
    assert back.problem["instructions"].value == ""
    assert back.problem["image"].value is None
    assert back.problem["editable"].source == "program.md:10"
    assert back.problem["metric"].candidates == ["val_bpb", "loss"]
    assert list(back.problem) == list(e.problem)


def test_unresolved_lists_names_in_file_order(tmp_path):
    e = make()
    assert e.unresolved() == ["problem.metric", "problem.image", "problem.direction"]
    p = tmp_path / "experiment.yaml"
    save(e, p)
    assert load(p).unresolved() == ["problem.metric", "problem.image", "problem.direction"]


def test_load_names_the_bad_field(tmp_path):
    p, data = good_data(tmp_path)
    data["loop"]["keep"] = {"value": "if_beter", "status": "read"}
    write(tmp_path, data)
    with pytest.raises(ExperimentError, match=r"loop\.keep.*if_beter.*if_better"):
        load(p)


def test_load_rejects_unknown_block_bad_status_and_broken_yaml(tmp_path):
    p, data = good_data(tmp_path)
    data["loop"]["colour"] = {"value": "red", "status": "read"}
    write(tmp_path, data)
    with pytest.raises(ExperimentError, match=r"loop\.colour"):
        load(p)

    p, data = good_data(tmp_path)
    data["problem"]["metric"]["status"] = "guessed"
    write(tmp_path, data)
    with pytest.raises(ExperimentError, match=r"problem\.metric.*guessed.*unresolved"):
        load(p)

    p.write_text("name: [unclosed\n")
    with pytest.raises(ExperimentError) as info:
        load(p)
    assert "\n" not in str(info.value).strip()

    with pytest.raises(ExperimentError, match="missing.yaml"):
        load(tmp_path / "missing.yaml")

    p, data = good_data(tmp_path)
    data["framework"] = "autogen"
    write(tmp_path, data)
    with pytest.raises(ExperimentError, match=r"framework.*autogen.*karpathy"):
        load(p)


@pytest.mark.parametrize("block,value", [("agents", 0), ("agents", True), ("groups", 0), ("groups", -1),
                                         ("stop_after", 0), ("stop_after", True), ("agents", "4")])
def test_load_rejects_bad_numbers(tmp_path, block, value):
    p, data = good_data(tmp_path)
    data["loop"][block] = {"value": value, "status": "read"}
    write(tmp_path, data)
    with pytest.raises(ExperimentError, match=rf"loop\.{block}"):
        load(p)


def test_stop_after_none_is_allowed(tmp_path):
    p, data = good_data(tmp_path)
    data["loop"]["stop_after"] = {"value": None, "status": "read"}
    write(tmp_path, data)
    assert load(p).loop["stop_after"].value is None


def test_load_rejects_a_field_that_is_not_a_mapping(tmp_path):
    p, data = good_data(tmp_path)
    data["problem"]["metric"] = "val_bpb"
    write(tmp_path, data)
    with pytest.raises(ExperimentError, match=r"problem\.metric"):
        load(p)


def _set_problem(tmp_path, name, value, status="read"):
    p, data = good_data(tmp_path)
    data["problem"][name] = {"value": value, "status": status}
    write(tmp_path, data)
    return p


@pytest.mark.parametrize("value", ["lowr", "Higher", None])
def test_load_rejects_bad_direction(tmp_path, value):
    p = _set_problem(tmp_path, "direction", value)
    with pytest.raises(ExperimentError, match=rf"problem\.direction.*{value}.*higher.*lower"):
        load(p)


@pytest.mark.parametrize("value", [0, -5, True, "60", 1.5])
def test_load_rejects_bad_timeout(tmp_path, value):
    p = _set_problem(tmp_path, "timeout_seconds", value)
    with pytest.raises(ExperimentError, match=rf"problem\.timeout_seconds.*{value}"):
        load(p)


@pytest.mark.parametrize("name,value,status", [
    ("direction", "higher", "read"), ("direction", "lower", "inferred"), ("timeout_seconds", 60, "read"),
    ("direction", None, "unresolved"), ("timeout_seconds", None, "unresolved"), ("direction", "lowr", "unresolved"),
])
def test_load_accepts_good_or_unresolved_direction_and_timeout(tmp_path, name, value, status):
    p = _set_problem(tmp_path, name, value, status)
    assert load(p).problem[name].value == value


@pytest.mark.parametrize("name", ["private", "private_absent"])
@pytest.mark.parametrize("value", ["hidden", ["answers", 3], ["answers", None], {"answers": True}])
def test_load_rejects_private_lists_that_are_not_lists_of_paths(tmp_path, name, value):
    p = _set_problem(tmp_path, name, value)
    with pytest.raises(ExperimentError, match=rf"problem\.{name} is .*; allowed: a list of paths") as err:
        load(p)
    assert "\n" not in str(err.value)


@pytest.mark.parametrize("name", ["private", "private_absent"])
@pytest.mark.parametrize("value,status", [(["answers", "key.txt"], "read"), ([], "default"), ("hidden", "unresolved"),
                                          ({"a": 1}, "unresolved")])
def test_load_accepts_private_lists_of_paths_or_unresolved(tmp_path, name, value, status):
    p = _set_problem(tmp_path, name, value, status)
    assert load(p).problem[name].value == value
