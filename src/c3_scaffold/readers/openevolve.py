"""Read an OpenEvolve task: `evaluator.py`, the `initial_program.*` starter and one YAML config."""
import ast
import re
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from c3_scaffold.blocks import is_count, row
from c3_scaffold.compiler import default_settings
from c3_scaffold.deps import python_dependencies
from c3_scaffold.model import Experiment, ExperimentError, Field
from c3_scaffold.readers import (MISSING, Candidate, experiment_name, experiment_source, field, load_yaml,
                                 parse_python, read_text, rel, submit_path, unresolved)

# OpenEvolve's dataclass defaults in openevolve/config.py at 3bbae63ca87276e072eef475fbd13a38d9cc3ae0.
OE_DEFAULTS = {
    "max_iterations": 10000, "evaluator.parallel_evaluations": 1, "database.num_islands": 5,
    "database.migration_interval": 50, "database.exploitation_ratio": 0.7, "database.feature_bins": 10,
    "evaluator.timeout": 300, "prompt.num_diverse_programs": 2,
}
OE_API_BASE = "https://api.openai.com/v1"      # LLMConfig.api_base
C3_BINS = 6
FIXED_NICHES = ("complexity", "score")         # c3's niches are code length and score


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_whole(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


class _Config:
    """One OpenEvolve config: values by dotted name, the line of each key, and which keys we used."""

    def __init__(self, root: Path, task_dir: Path, config: Path | None):
        self.doc: dict = {}
        self.lines: dict[str, int] = {}
        self.error = ""
        self.shown = ""
        self.used: set[str] = set()
        if config is None:
            return
        self.shown = rel(task_dir / config, root)
        doc, lines, why = load_yaml(task_dir / config)
        if why:
            self.error = f"cannot read the config {self.shown}: {why}"
        elif not isinstance(doc, dict):
            self.error = f"the config {self.shown} does not hold a mapping at the top level"
        else:
            self.doc, self.lines = doc, lines

    def get(self, dotted: str) -> Any:
        """The value at a dotted name, or MISSING. Marks the name as used."""
        node: Any = self.doc
        for part in dotted.split("."):
            if isinstance(node, dict) and part in node:
                node = node[part]
            elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
                node = node[int(part)]
            else:
                return MISSING
        self.used.add(dotted)
        return node

    def source(self, dotted: str) -> str:
        return f"{self.shown}:{self.lines.get(dotted, 1)}"

    def leaves(self) -> list[tuple[str, Any]]:
        """Every leaf by dotted name. Lists are leaves unless every item is a mapping."""
        out: list[tuple[str, Any]] = []

        def walk(value: Any, name: str) -> None:
            if isinstance(value, dict) and value:
                for k, v in value.items():
                    walk(v, f"{name}.{k}" if name else str(k))
            elif isinstance(value, list) and value and all(isinstance(v, dict) for v in value):
                for i, v in enumerate(value):
                    walk(v, f"{name}.{i}")
            else:
                out.append((name, value))

        walk(self.doc, "")
        return out

    def unused(self) -> list[tuple[str, Any]]:
        def covered(name: str) -> bool:
            parts = name.split(".")
            return any(".".join(parts[:n]) in self.used for n in range(1, len(parts) + 1))
        return [(name, value) for name, value in self.leaves() if not covered(name)]


def _value(cfg: _Config, key: str, valid: Callable[[Any], bool], expected: str, default: Any = MISSING) -> Field:
    """A config value as `read`, OpenEvolve's default as `default`, or `unresolved`."""
    if cfg.error:
        return unresolved(cfg.error)
    default = OE_DEFAULTS[key] if default is MISSING else default
    v = cfg.get(key)
    if v is MISSING:
        where = "the config" if cfg.shown else "the task, which has no config"
        return field(default, "default", why=f"{key} is not in {where}, so OpenEvolve's default {default} applies")
    if not valid(v):
        return unresolved(f"{key} is {v!r} at {cfg.source(key)}; expected {expected}")
    return field(v, "read", cfg.source(key))


def _starters(task_dir: Path) -> list[str]:
    return sorted(p.name for p in task_dir.glob("initial_program.*") if p.is_file())


def _editable(root: Path, task_dir: Path) -> Field:
    names = _starters(task_dir)
    if len(names) == 1:
        return field(names, "inferred", f"{rel(task_dir / names[0], root)}:1",
                     "the one file named initial_program.* in the task folder; OpenEvolve takes the starter "
                     "as a command-line argument, so the name is a convention")
    if not names:
        return unresolved("there is no file named initial_program.* in the task folder")
    return unresolved("OpenEvolve evolves one program, but the task folder has several initial_program.* files",
                      candidates=names)


def _metric_and_evaluator(root: Path, task_dir: Path) -> tuple[Field, Field]:
    path = task_dir / "evaluator.py"
    shown = rel(path, root)
    tree, why = parse_python(path)
    if tree is None:
        return unresolved(f"cannot read the evaluator: {why}"), unresolved(why)
    evaluate = next((n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                     and n.name == "evaluate"), None)
    evaluator = (field("evaluator.py", "read", f"{shown}:{evaluate.lineno}", "evaluate(program_path) in evaluator.py")
                 if evaluate is not None else unresolved(f"{shown} has no top-level evaluate function"))
    uses = sorted(n.lineno for n in ast.walk(tree) if isinstance(n, ast.Constant) and n.value == "combined_score")
    if uses:
        return field("combined_score", "read", f"{shown}:{uses[0]}",
                     "OpenEvolve ranks programs by combined_score, which the evaluator returns"), evaluator
    keys: list[tuple[int, int, str]] = []
    for node in ast.walk(tree):
        dicts: list[ast.AST] = []
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict):
            dicts.append(node.value)
        if isinstance(node, ast.Call):
            dicts += [kw.value for kw in node.keywords if kw.arg == "metrics"]
            func = node.func
            if (func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")) == "EvaluationResult":
                dicts += node.args[:1]
        for d in dicts:
            if isinstance(d, ast.Dict):
                keys += [(k.lineno, k.col_offset, k.value) for k in d.keys
                         if isinstance(k, ast.Constant) and isinstance(k.value, str)]
    candidates = list(dict.fromkeys(k for _, _, k in sorted(keys)))
    return unresolved(f"{shown} never mentions combined_score, so OpenEvolve averages its metrics; "
                      "choose one of the metric names", candidates), evaluator


def _hardware(root: Path, task_dir: Path, files: list[str]) -> Field | None:
    for name in files:
        text, _ = read_text(task_dir / name)
        for number, line in enumerate((text or "").splitlines(), 1):
            if re.search("cuda", line, re.IGNORECASE):
                return field("l40", "default", why=f"`cuda` appears at {rel(task_dir / name, root)}:{number}, "
                                                    "so the task needs a GPU; l40 is our default GPU")
    return None


def _model(cfg: _Config, dropped: list[dict]) -> Field:
    default = default_settings(row("openevolve"))["model"]
    if cfg.error:
        return field(default, "default", why=f"our default, because {cfg.error}")
    models: list[tuple[str, float, str, Any, str]] = []   # name, weight, key of the name, own api_base, key of the weight
    listed = cfg.get("llm.models")
    cfg.used.discard("llm.models")          # only the keys we use; the rest of each model is listed as dropped
    if isinstance(listed, list):
        for i, m in enumerate(listed):
            if isinstance(m, dict) and isinstance(m.get("name"), str):
                cfg.used.update(f"llm.models.{i}.{k}" for k in ("name", "weight", "api_base"))
                w = m.get("weight", 1.0)
                models.append((m["name"], w if _is_number(w) else 1.0, f"llm.models.{i}.name", m.get("api_base"),
                               f"llm.models.{i}.weight"))
    for which, default_weight in (("primary", 1.0), ("secondary", 0.2)):     # LLMConfig.__post_init__
        name, weight = cfg.get(f"llm.{which}_model"), cfg.get(f"llm.{which}_model_weight")
        if not (isinstance(name, str) and name):
            continue
        if which == "secondary" and _is_number(weight) and weight <= 0:
            dropped.append({"name": f"llm.{which}_model", "value": name,
                            "why": f"secondary_model_weight is {weight}, so OpenEvolve does not use this model"})
            continue
        models.append((name, weight if _is_number(weight) else default_weight, f"llm.{which}_model", None,
                       f"llm.{which}_model_weight"))
    base = cfg.get("llm.api_base")
    base = base if isinstance(base, str) else OE_API_BASE
    if not models:
        return field(default, "default", why="our default, because the config names no model")
    chosen = max(models, key=lambda m: m[1])            # the first of the heaviest
    api = chosen[3] if isinstance(chosen[3], str) else base
    host = urlparse(api).hostname or ""
    if host == "openrouter.ai" or host.endswith(".openrouter.ai"):
        for m in models:
            if m is not chosen:
                dropped.append({"name": m[2], "value": m[0],
                                "why": f"c3 runs one model per agent set; we use the heaviest, {chosen[0]}"})
        return field(chosen[0], "read", cfg.source(chosen[2]), f"the heaviest model, weight {chosen[1]}"
                     + ("" if chosen[4] in cfg.lines else " (OpenEvolve's default weight)"))
    reason = f"api_base is {api}, not OpenRouter, and c3 calls models through OpenRouter"
    for m in models:
        dropped.append({"name": m[2], "value": m[0], "why": reason})
    return field(default, "default", why=f"our default, because {reason}")


def read_openevolve(root: Path, c: Candidate, config: Path | None) -> Experiment:
    root = Path(root)
    task_dir = root / c.task
    if config is None and len(c.configs) > 1:
        raise ExperimentError(f"{c.task.as_posix()} has several configs ({', '.join(p.as_posix() for p in c.configs)}); "
                              "choose one with --config.")
    if config is None and c.configs:
        config = c.configs[0]
    cfg = _Config(root, task_dir, config)
    dropped: list[dict] = []

    # --- Problem
    editable = _editable(root, task_dir)
    metric, evaluator = _metric_and_evaluator(root, task_dir)
    code = ["evaluator.py", *_starters(task_dir)]
    problem: dict[str, Field] = {
        "editable": editable,
        "submit": submit_path(editable),
        "evaluator": evaluator,
        "metric": metric,
        "direction": field("higher", "default", why="OpenEvolve always maximises its metric"),
        "timeout_seconds": _value(cfg, "evaluator.timeout", is_count, "an integer of at least 1"),
    }
    if cfg.error:
        problem["instructions"] = unresolved(cfg.error)
    else:
        message = cfg.get("prompt.system_message")
        if isinstance(message, str):
            problem["instructions"] = field(message, "read", cfg.source("prompt.system_message"))
        elif message is MISSING:
            problem["instructions"] = unresolved(
                "the config has no prompt.system_message; OpenEvolve then uses its built-in message, which we do not copy")
        else:
            problem["instructions"] = unresolved(f"prompt.system_message is {message!r}, not text")
    problem["dependencies"] = python_dependencies(task_dir, [Path(n) for n in code], root=root)
    problem["private"] = field(["."], "default", why="OpenEvolve shows the model only the program, so the evaluator's "
                                                      "folder (the task folder, apart from the editable files) is not "
                                                      "given to agents")
    hardware = _hardware(root, task_dir, code)
    if hardware is not None:
        problem["hardware"] = hardware

    # --- Loop
    loop = {k: field(v, "default", why="OpenEvolve's loop") for k, v in row("openevolve").items()}
    groups = _value(cfg, "database.num_islands", is_count, "an integer of at least 1")
    parallel = _value(cfg, "evaluator.parallel_evaluations", is_count, "an integer of at least 1")
    loop["groups"] = groups
    loop["stop_after"] = _value(cfg, "max_iterations", is_count, "an integer of at least 1")
    if groups.status == "unresolved" or parallel.status == "unresolved":
        loop["agents"] = unresolved(" ".join(dict.fromkeys(
            f.why for f in (parallel, groups) if f.status == "unresolved")))
    elif parallel.value >= groups.value:
        loop["agents"] = field(parallel.value, parallel.status, parallel.source,
                               parallel.why or "evaluator.parallel_evaluations")
    else:
        loop["agents"] = field(groups.value, "inferred", groups.source,
                               f"parallel_evaluations is {parallel.value} but num_islands is {groups.value}; c3 ties "
                               f"each agent to one island, so we raise agents to {groups.value}, and more evaluations "
                               "run at once than the repo asked for")

    # --- Settings
    loop_values = {k: f.value for k, f in loop.items()}
    settings = {k: field(v, "default", why="our default" if k in ("model", "usd", "minutes")
                         else "our fixed text" if k.endswith("_prompt") else "the value in c3's examples")
                for k, v in default_settings(loop_values).items()}
    if cfg.error:
        for k in ("exploit", "inspirations", "bins", "every"):
            settings[k].why += f", because {cfg.error}"
    else:
        exploit = _value(cfg, "database.exploitation_ratio", lambda v: _is_number(v) and 0 <= v <= 1,
                         "a number from 0 to 1")
        settings["exploit"] = exploit if exploit.status != "unresolved" else \
            field(settings["exploit"].value, "unresolved", why=exploit.why)
        own = cfg.get("prompt.num_inspirations")
        if own is not MISSING and own is not None:
            key = "prompt.num_inspirations"
        else:
            key = "prompt.num_diverse_programs"
        inspirations = _value(cfg, key, _is_whole, "a whole number", default=OE_DEFAULTS["prompt.num_diverse_programs"])
        settings["inspirations"] = inspirations if inspirations.status != "unresolved" else \
            field(settings["inspirations"].value, "unresolved", why=inspirations.why)
        bins_raw = cfg.get("database.feature_bins")
        if isinstance(bins_raw, dict):
            dropped.append({"name": "database.feature_bins", "value": bins_raw,
                            "why": f"bins per feature dimension; c3 uses one count for both niches, so we use c3's {C3_BINS}"})
            settings["bins"] = field(C3_BINS, "default", why="c3's value, because feature_bins is per dimension")
        else:
            bins = _value(cfg, "database.feature_bins", is_count, "an integer of at least 1")
            settings["bins"] = bins if bins.status != "unresolved" else \
                field(settings["bins"].value, "unresolved", why=bins.why)
        dims = cfg.get("database.feature_dimensions")
        if dims is not MISSING:
            other = [d for d in dims if d not in FIXED_NICHES] if isinstance(dims, list) else dims
            if other:
                dropped.append({"name": "database.feature_dimensions", "value": other,
                                "why": "c3's niches are code length and score; complexity maps to code length"})
        interval = _value(cfg, "database.migration_interval", is_count, "an integer of at least 1")
        if interval.status == "unresolved" or groups.status == "unresolved":
            settings["every"] = field(settings["every"].value, "unresolved",
                                      why=interval.why if interval.status == "unresolved" else groups.why)
        else:
            both_read = interval.status == "read" and groups.status == "read"
            settings["every"] = field(
                interval.value * groups.value, "read" if both_read else "default",
                interval.source if interval.status == "read" else groups.source,
                f"migration_interval {interval.value} ({interval.status}) times num_islands {groups.value} "
                f"({groups.status}): OpenEvolve migrates when an island has advanced that many generations, "
                "while c3 counts the scores of all islands")
    settings["model"] = _model(cfg, dropped)

    used_names = {d["name"] for d in dropped}
    for name, value in cfg.unused():
        if name not in used_names:
            dropped.append({"name": name, "value": value, "why": "no c3 equivalent"})

    return Experiment(experiment_name(root, c.task), "openevolve", experiment_source(root, c.task),
                      problem, loop, settings, dropped)
