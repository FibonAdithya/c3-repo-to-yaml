"""Helpers shared by the compiler tests: read c3's example files and bring documents to a form that can be compared."""
import json
import re
from copy import deepcopy
from pathlib import Path
from typing import Any

from c3_scaffold.yamlio import load_all

EXAMPLE = Path(__file__).parent / "fixtures" / "c3-example"
_WHOLE_PARAM = re.compile(r"=params\.([A-Za-z_]\w*)")
_PARAM = re.compile(r"\bparams\.([A-Za-z_]\w*)")


def _drop_descriptions(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _drop_descriptions(v) for k, v in value.items() if k != "description"}
    if isinstance(value, list):
        return [_drop_descriptions(v) for v in value]
    return value


def _resolve(value: Any, params: dict[str, Any]) -> Any:
    """Replace `=params.x` by the value of x, and `params.x` inside an expression by its JSON literal."""
    if isinstance(value, dict):
        return {k: _resolve(v, params) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve(v, params) for v in value]
    if isinstance(value, str):
        whole = _WHOLE_PARAM.fullmatch(value)
        if whole:
            return deepcopy(params[whole.group(1)])     # a missing param raises KeyError, so the test fails
        return _PARAM.sub(lambda m: json.dumps(params[m.group(1)]), value)
    return value


def normalise(docs: list[dict]) -> dict[tuple[str, str], dict]:
    """Documents by (kind, name), without descriptions, params resolved, and without the Swarm's params and parts."""
    params: dict[str, Any] = {}
    for doc in docs:
        if doc.get("kind") == "Swarm":
            params.update(doc["spec"].get("params") or {})
    out: dict[tuple[str, str], dict] = {}
    for doc in docs:
        doc = _resolve(_drop_descriptions(doc), params)
        if doc["kind"] == "Swarm":
            doc["spec"].pop("params", None)
            doc["spec"].pop("parts", None)
        key = (doc["kind"], doc["metadata"]["name"])
        assert key not in out, f"two documents are named {key}"
        out[key] = doc
    return out


def example_docs(loop_name: str) -> list[dict]:
    """The example's swarm.yaml and its own parts (those inside its folder), without the problem's evaluator."""
    base = (EXAMPLE / loop_name).resolve()
    docs = load_all((base / "swarm.yaml").read_text(encoding="utf-8"))
    swarm = next(d for d in docs if d["kind"] == "Swarm")
    for part in swarm["spec"].get("parts", []):
        part_path = (base / part).resolve()
        if part_path.is_relative_to(base):
            docs += load_all(part_path.read_text(encoding="utf-8"))
    return docs


def _only(docs: dict[tuple[str, str], dict], kind: str) -> dict:
    found = [d for (k, _), d in docs.items() if k == kind]
    assert len(found) == 1, f"expected one {kind}, found {len(found)}"
    return found[0]


def settings_from_example(example: str) -> tuple[dict[str, Any], str, dict | None]:
    """The settings, starter and evaluator inputs that the example uses, read from its files. No block values."""
    docs = normalise(example_docs(example))
    swarm, role, agent_set = _only(docs, "Swarm"), _only(docs, "Role"), _only(docs, "AgentSet")
    states = role["spec"]["states"]
    work = next(s for name, s in states.items() if "run" in s and name != "reflecting")
    settings: dict[str, Any] = {
        "model": agent_set["spec"]["template"]["model"],
        "usd": swarm["spec"]["limits"]["usd"],
        "minutes": swarm["spec"]["limits"]["minutes"],
        "turn_minutes": work["run"]["limit"]["minutes"],
        "working_prompt": work["run"]["instruct"],
    }
    if "reflecting" in states:
        settings["reflect_minutes"] = states["reflecting"]["run"]["limit"]["minutes"]
        settings["reflecting_prompt"] = states["reflecting"]["run"]["instruct"]
    if "picking" in states:
        sample = states["picking"]["do"][0]["call"]["with"]
        settings["exploit"], settings["inspirations"] = sample["exploit"], sample["k"]
    returned = states["scoring"]["on"]["returned"]
    for branch in returned if isinstance(returned, list) else [returned]:
        for action in branch.get("do", []) if isinstance(branch, dict) else []:
            if action.get("call", {}).get("fn") == "map-elites.insert":
                settings["bins"] = action["call"]["with"]["bins"][0]
            if "tell" in action:
                settings["pivot_after"] = int(re.search(r">=\s*(\d+)", action["when"]).group(1))
    rules = {name: d["spec"] for (k, name), d in docs.items() if k == "Rule"}
    if "copy-best-to-next-island" in rules:
        settings["every"] = rules["copy-best-to-next-island"]["on"]["count"]
    if "move-to-weakest-group" in rules:
        move = rules["move-to-weakest-group"]
        settings["every"] = move["on"]["count"]
        settings["window"] = move["do"][0]["call"]["with"]["window"]
        settings["movers"] = move["do"][0]["call"]["with"]["k"]
    if "tidy-notes" in rules:
        settings["tidy_every"] = rules["tidy-notes"]["on"]["count"]
    call_with = states["scoring"]["do"][0]["call"].get("with")
    return settings, agent_set["spec"]["template"]["starter"], call_with
