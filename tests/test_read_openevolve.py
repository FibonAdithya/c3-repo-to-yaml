from pathlib import Path

from c3_scaffold.blocks import ROWS
from c3_scaffold.model import Field, load, save
from c3_scaffold.readers import Candidate, detect, read, submit_path
from c3_scaffold.readers.openevolve import read_openevolve

ROOT = Path(__file__).parent / "fixtures" / "repos" / "openevolve"
CP = Path("examples/circle_packing")
RUST = Path("examples/rust_adaptive_sort")
EVALUATOR = "def evaluate(program_path):\n    return {'combined_score': 1.0}\n"


def values(section: dict[str, Field]) -> dict:
    return {k: f.value for k, f in section.items()}


def candidate(task: Path) -> Candidate:
    return next(c for c in detect(ROOT) if c.task == task)


def write(base: Path, files: dict[str, str | bytes]) -> Path:
    for name, content in files.items():
        p = base / name
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            p.write_bytes(content)
        else:
            p.write_text(content, encoding="utf-8")
    return base


def test_circle_packing_phase_1():
    e = read_openevolve(ROOT, candidate(CP), Path("config_phase_1.yaml"))
    assert values(e.loop) == {**ROWS["openevolve"], "agents": 4, "groups": 4, "stop_after": 100}
    assert e.problem["metric"].value == "combined_score" and e.problem["direction"].value == "higher"
    assert e.problem["timeout_seconds"].value == 60
    assert e.problem["editable"].value == ["initial_program.py"]
    assert e.problem["dependencies"].value == ["matplotlib", "scipy"]
    assert e.settings["every"].value == 200 and e.settings["exploit"].value == 0.7
    assert e.settings["model"].value == "google/gemini-2.0-flash-001"
    assert "anthropic/claude-3.7-sonnet" in [d["value"] for d in e.dropped]
    assert e.problem["timeout_seconds"].source == "examples/circle_packing/config_phase_1.yaml:48"   # not llm.timeout on line 19
    assert e.problem["submit"].value == "initial_program.py" and e.name == "circle-packing"


def test_circle_packing_sources_and_statuses():
    e = read_openevolve(ROOT, candidate(CP), Path("config_phase_1.yaml"))
    cfg = "examples/circle_packing/config_phase_1.yaml"
    assert (e.loop["groups"].status, e.loop["groups"].source) == ("read", f"{cfg}:42")
    assert (e.loop["agents"].status, e.loop["agents"].source) == ("read", f"{cfg}:51")
    assert (e.loop["stop_after"].status, e.loop["stop_after"].source) == ("read", f"{cfg}:2")
    assert (e.settings["model"].status, e.settings["model"].source) == ("read", f"{cfg}:8")
    assert (e.settings["exploit"].status, e.settings["exploit"].source) == ("read", f"{cfg}:44")
    assert e.settings["every"].status == "default" and "migration_interval" in e.settings["every"].why
    assert (e.settings["bins"].value, e.settings["bins"].status) == (10, "default")
    assert (e.settings["usd"].value, e.settings["minutes"].value) == (5, 30)
    assert e.problem["instructions"].value.startswith("You are an expert mathematician")
    assert e.problem["instructions"].source == f"{cfg}:23"
    assert e.problem["evaluator"].value == "evaluator.py"
    assert e.problem["dependencies"].status == "read"
    assert "hardware" not in e.problem
    names = {d["name"] for d in e.dropped}
    assert {"llm.timeout", "llm.temperature", "checkpoint_interval", "evaluator.cascade_evaluation"} <= names
    assert not names & {"evaluator.timeout", "max_iterations", "database.num_islands", "llm.primary_model"}
    assert e.source == {"repo": str(ROOT), "commit": "", "task": "examples/circle_packing"}
    assert e.unresolved() == []


def test_experiment_survives_save_and_load(tmp_path):
    e = read_openevolve(ROOT, candidate(CP), Path("config_phase_1.yaml"))
    save(e, tmp_path / "experiment.yaml")
    assert load(tmp_path / "experiment.yaml") == e


def test_read_dispatches_to_openevolve():
    assert read(ROOT, candidate(CP), Path("config_phase_1.yaml")) == \
        read_openevolve(ROOT, candidate(CP), Path("config_phase_1.yaml"))


def test_phase_2_raises_agents_to_the_islands():
    e = read_openevolve(ROOT, candidate(CP), Path("config_phase_2.yaml"))
    agents = e.loop["agents"]
    assert (agents.value, agents.status, e.loop["groups"].value) == (5, "inferred", 5)
    assert "parallel_evaluations" in agents.why and "num_islands" in agents.why
    assert "4" in agents.why and "5" in agents.why
    assert e.settings["every"].value == 250


def test_model_is_default_when_api_base_is_not_openrouter(tmp_path):
    write(tmp_path, {
        "evaluator.py": EVALUATOR, "initial_program.py": "x = 1\n",
        "config.yaml": "max_iterations: 3\nllm:\n  primary_model: claude-3-7-sonnet\n"
                       "  api_base: https://api.anthropic.com/v1\n"})
    e = read_openevolve(tmp_path, Candidate("openevolve", Path("."), [Path("config.yaml")]), Path("config.yaml"))
    assert (e.settings["model"].value, e.settings["model"].status) == ("openai/gpt-6-luna", "default")
    assert "api.anthropic.com" in e.settings["model"].why
    assert "claude-3-7-sonnet" in [d["value"] for d in e.dropped]


def test_anthropic_config_of_circle_packing_uses_the_default_model():
    e = read_openevolve(ROOT, candidate(CP), Path("config_phase_1_anthropic.yaml"))
    assert e.settings["model"].value == "openai/gpt-6-luna"


def test_models_list_takes_the_heaviest(tmp_path):
    write(tmp_path, {
        "evaluator.py": EVALUATOR, "initial_program.py": "x = 1\n",
        "config.yaml": "llm:\n  api_base: https://openrouter.ai/api/v1\n  models:\n"
                       "    - name: a/light\n      weight: 0.2\n    - name: b/heavy\n      weight: 0.8\n"})
    e = read_openevolve(tmp_path, Candidate("openevolve", Path("."), [Path("config.yaml")]), Path("config.yaml"))
    assert (e.settings["model"].value, e.settings["model"].source) == ("b/heavy", "config.yaml:6")
    assert "a/light" in [d["value"] for d in e.dropped]


def test_missing_combined_score_is_unresolved():
    e = read_openevolve(ROOT, candidate(RUST), Path("config.yaml"))
    metric = e.problem["metric"]
    assert metric.status == "unresolved" and metric.value is None
    assert metric.candidates[:2] == ["score", "compile_success"]      # in the order they appear
    assert "performance_score" in metric.candidates and "combined_score" not in metric.candidates
    assert e.problem["editable"].value == ["initial_program.rs"]
    assert e.settings["bins"].value == 8 and e.settings["inspirations"].value == 3
    assert "database.feature_dimensions" in [d["name"] for d in e.dropped]
    deps = e.problem["dependencies"]
    assert (deps.value, deps.status) == (["numpy>=1.22.0", "openevolve"], "inferred")
    assert "requirements.txt" in deps.why and "evaluator.py:10" in deps.why


def test_two_starter_files_are_unresolved(tmp_path):
    write(tmp_path, {"evaluator.py": EVALUATOR, "initial_program.py": "x = 1\n", "initial_program.rs": "fn main(){}\n",
                     "config.yaml": "max_iterations: 3\n"})
    e = read_openevolve(tmp_path, Candidate("openevolve", Path("."), [Path("config.yaml")]), Path("config.yaml"))
    editable = e.problem["editable"]
    assert editable.status == "unresolved"
    assert editable.candidates == ["initial_program.py", "initial_program.rs"]
    assert e.problem["submit"].status == "unresolved"


def test_broken_config_leaves_other_fields_read(tmp_path):
    write(tmp_path, {"evaluator.py": EVALUATOR, "initial_program.py": "x = 1\n", "config.yaml": "a: ["})
    e = read_openevolve(tmp_path, Candidate("openevolve", Path("."), [Path("config.yaml")]), Path("config.yaml"))
    for f in (e.loop["agents"], e.loop["groups"], e.loop["stop_after"], e.problem["timeout_seconds"],
              e.problem["instructions"]):
        assert f.status == "unresolved" and f.value is None
        assert "config.yaml" in f.why and "expected" in f.why        # PyYAML's parse error
    assert (e.problem["metric"].value, e.problem["metric"].status) == ("combined_score", "read")
    assert (e.problem["editable"].value, e.problem["editable"].status) == (["initial_program.py"], "inferred")
    save(e, tmp_path / "experiment.yaml")
    assert load(tmp_path / "experiment.yaml") == e


def test_no_config_gives_openevolve_defaults(tmp_path):
    write(tmp_path, {"evaluator.py": "import openevolve\n" + EVALUATOR, "initial_program.py": "x = 1\n"})
    [c] = detect(tmp_path)
    e = read_openevolve(tmp_path, c, None)
    assert (e.loop["groups"].value, e.loop["groups"].status) == (5, "default")
    assert (e.loop["agents"].value, e.loop["agents"].status) == (5, "inferred")
    assert (e.loop["stop_after"].value, e.loop["stop_after"].status) == (10000, "default")
    assert (e.problem["timeout_seconds"].value, e.problem["timeout_seconds"].status) == (300, "default")
    assert (e.settings["every"].value, e.settings["every"].status) == (250, "default")
    assert (e.settings["model"].value, e.settings["model"].status) == ("openai/gpt-6-luna", "default")
    assert e.name == tmp_path.name.lower().replace("_", "-")


def test_zero_values_in_the_config_are_not_treated_as_missing(tmp_path):
    write(tmp_path, {"evaluator.py": EVALUATOR, "initial_program.py": "x = 1\n",
                     "config.yaml": "max_iterations: 0\ndatabase:\n  num_islands: 0\n  exploitation_ratio: 0\n"
                                    "prompt:\n  num_inspirations: 0\n"})
    e = read_openevolve(tmp_path, Candidate("openevolve", Path("."), [Path("config.yaml")]), Path("config.yaml"))
    assert e.loop["stop_after"].status == "unresolved" and e.loop["groups"].status == "unresolved"
    assert (e.settings["exploit"].value, e.settings["exploit"].status) == (0, "read")
    assert (e.settings["inspirations"].value, e.settings["inspirations"].status) == (0, "read")


def test_submit_path():
    one = submit_path(Field(["a.py"], "read", source="x:1"))
    assert (one.value, one.status, one.source) == ("a.py", "read", "x:1")
    deep = submit_path(Field(["src/a/x.py", "src/a/y.py", "src/a/b/z.py"], "read"))
    assert (deep.value, deep.status) == ("src/a", "inferred")
    folder = submit_path(Field(["src/a.py", "src/b.py"], "inferred"))
    assert (folder.value, folder.status) == ("src", "inferred")
    whole = submit_path(Field(["a.py", "b.py"], "read"))
    assert whole.status == "unresolved" and whole.value is None
    assert "one path" in whole.why and "swarm submit ." in whole.why
    gone = submit_path(Field(None, "unresolved", why="two starters"))
    assert gone.status == "unresolved" and "editable" in gone.why


def test_non_utf8_evaluator_is_unresolved_not_a_crash(tmp_path):
    write(tmp_path, {"evaluator.py": b"def evaluate(p):\n    return {'combined_score': '\xff'}\n",
                     "initial_program.py": "x = 1\n", "config.yaml": "max_iterations: 7\n"})
    e = read_openevolve(tmp_path, Candidate("openevolve", Path("."), [Path("config.yaml")]), Path("config.yaml"))
    assert e.problem["metric"].status == "unresolved" and "UTF-8" in e.problem["metric"].why
    assert e.problem["dependencies"].status == "unresolved"
    assert (e.loop["stop_after"].value, e.loop["stop_after"].status) == (7, "read")


def test_cuda_in_the_code_asks_for_l40(tmp_path):
    write(tmp_path, {"evaluator.py": EVALUATOR, "initial_program.py": "import torch\nd = torch.cuda.is_available()\n",
                     "config.yaml": "max_iterations: 3\n"})
    e = read_openevolve(tmp_path, Candidate("openevolve", Path("."), [Path("config.yaml")]), Path("config.yaml"))
    hw = e.problem["hardware"]
    assert (hw.value, hw.status) == ("l40", "default") and "initial_program.py:2" in hw.why


def test_reading_never_imports_or_runs_repo_code(tmp_path):
    marker = tmp_path / "marker"
    repo = write(tmp_path / "repo", {
        "evaluator.py": f"open({str(marker)!r}, 'w').write('ran')\nimport helper\n" + EVALUATOR,
        "helper.py": f"open({str(marker)!r}, 'w').write('imported')\n",
        "initial_program.py": f"open({str(marker)!r}, 'w').write('ran')\n",
        "config.yaml": "max_iterations: 3\n"})
    [c] = detect(repo)
    e = read(repo, c, Path("config.yaml"))
    assert e.problem["metric"].value == "combined_score"
    assert not marker.exists()


def test_several_configs_without_a_choice_raise():
    import pytest
    from c3_scaffold.model import ExperimentError
    with pytest.raises(ExperimentError, match="--config"):
        read_openevolve(ROOT, candidate(CP), None)


def test_bad_yaml_values_leave_the_config_unresolved_not_a_crash(tmp_path):
    for text, reason in (("max_iterations: 3\nfoo: 2001-13-45\n", "month"), ("a: &x [*x]\n", "recursive")):
        write(tmp_path, {"evaluator.py": EVALUATOR, "initial_program.py": "x = 1\n", "config.yaml": text})
        e = read_openevolve(tmp_path, Candidate("openevolve", Path("."), [Path("config.yaml")]), Path("config.yaml"))
        for f in (e.loop["groups"], e.loop["stop_after"], e.problem["timeout_seconds"]):
            assert f.status == "unresolved" and reason in f.why and "config.yaml" in f.why
        assert e.problem["metric"].value == "combined_score"


def test_secondary_model_without_weight_takes_openevolves_0_2(tmp_path):
    write(tmp_path, {"evaluator.py": EVALUATOR, "initial_program.py": "x = 1\n",
                     "config.yaml": "llm:\n  api_base: https://openrouter.ai/api/v1\n  primary_model: a/primary\n"
                                    "  primary_model_weight: 0.5\n  secondary_model: b/secondary\n"})
    e = read_openevolve(tmp_path, Candidate("openevolve", Path("."), [Path("config.yaml")]), Path("config.yaml"))
    assert (e.settings["model"].value, e.settings["model"].source) == ("a/primary", "config.yaml:3")
    assert "b/secondary" in [d["value"] for d in e.dropped]


def test_secondary_model_with_weight_0_is_dropped_and_never_chosen(tmp_path):
    write(tmp_path, {"evaluator.py": EVALUATOR, "initial_program.py": "x = 1\n",
                     "config.yaml": "llm:\n  api_base: https://openrouter.ai/api/v1\n  primary_model: a/primary\n"
                                    "  primary_model_weight: 0\n  secondary_model: b/secondary\n"
                                    "  secondary_model_weight: 0\n"})
    e = read_openevolve(tmp_path, Candidate("openevolve", Path("."), [Path("config.yaml")]), Path("config.yaml"))
    assert e.settings["model"].value == "a/primary"
    [d] = [d for d in e.dropped if d["value"] == "b/secondary"]
    assert d["name"] == "llm.secondary_model" and "secondary_model_weight is 0" in d["why"]
