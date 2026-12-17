"""Helpers shared by the tests: read c3's example files, bring documents to a form that can be compared, load a
`judge/entry.py` in the test process, and check the group kills that the signal recorder of conftest.py saw."""
import importlib.util
import itertools
import json
import re
import signal
import uuid
from copy import deepcopy
from pathlib import Path
from typing import Any

from c3_scaffold.blocks import BLOCKS, LIST_BLOCKS, ROWS, conflicts
from c3_scaffold.compiler import compile_loop, default_settings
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


# --- The pair combinations, shared by the c3 dry-run test and the local name check ---------------------------------

NUMBER_VALUES = {"agents": [1, 4], "groups": [1, 2], "stop_after": [None, 9]}


def block_values(block: str) -> list:
    """Every allowed value of a block; every subset for a list block, and two values for a number block."""
    if block in NUMBER_VALUES:
        return NUMBER_VALUES[block]
    allowed = list(BLOCKS[block])
    if block in LIST_BLOCKS:
        return [list(c) for n in range(len(allowed) + 1) for c in itertools.combinations(allowed, n)]
    return allowed


def docs_for(loop: dict) -> list[dict]:
    return compile_loop("pairs", loop, default_settings(loop), "starter", parts=["evaluator.yaml"])


def pair_loops() -> list[dict]:
    """Each row with every pair of its blocks set to every allowed value, without conflicts or repeated output."""
    seen, found = set(), []
    for base in ROWS.values():
        for a, b in itertools.combinations(BLOCKS, 2):
            for va, vb in itertools.product(block_values(a), block_values(b)):
                loop = {**base, a: va, b: vb}
                if conflicts(loop):
                    continue
                key = json.dumps(docs_for(loop), sort_keys=True)
                if key not in seen:
                    seen.add(key)
                    found.append(loop)
    return found


# --- Names that documents use but do not define -------------------------------------------------------------------

_STORE_USE = re.compile(r"\b(?:store|store_all|best|since_best)\('([^']*)'")
_REF_USE = re.compile(r"\bref\('([^']*)'\)")
_LABEL_USE = re.compile(r"\b(?:self|a)\.labels\.(\w+)|\b(?:labels|weakest)\('([^']*)'\)")
_CONTEXT_USE = re.compile(r"\bcontext\.(\w+)")


def _nodes(value: Any):
    """Every dict, list and string inside `value`, `value` included."""
    yield value
    children = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    for child in children:
        yield from _nodes(child)


def _state_targets(state: dict) -> list[str]:
    """The states that a state's `after` and `on` branches name, and every `then` inside it."""
    targets = []
    for branches in (state.get("run", {}).get("after", {}), state.get("on", {})):
        for branch in branches.values():
            if isinstance(branch, str):
                targets.append(branch)
    targets += [n["then"] for n in _nodes(state) if isinstance(n, dict) and isinstance(n.get("then"), str)]
    return targets


def dangling(docs: list[dict]) -> list[str]:
    """One sentence per name that the documents use but do not define. Params are resolved first, so the prompts are
    checked too. The function `evaluator` is defined by the problem's part and is always allowed."""
    docs = list(normalise(docs).values())
    named: dict[str, dict[str, dict]] = {}
    for doc in docs:
        named.setdefault(doc["kind"], {})[doc["metadata"]["name"]] = doc
    stores, refs = set(named.get("Store", {})), set(named.get("Ref", {}))
    ops = {name: set(d["spec"].get("ops", {})) for name, d in named.get("Function", {}).items()}
    labels = {d["spec"]["spread"]["label"] for d in named.get("AgentSet", {}).values() if "spread" in d["spec"]}
    found: list[str] = []

    def need(where: str, what: str, name: str, ok: bool) -> None:
        if not ok:
            found.append(f"{where}: {what} {name!r} is not defined")

    for doc in docs:
        where = f"{doc['kind']}/{doc['metadata']['name']}"
        spec = doc["spec"]
        for node in _nodes(doc):
            if isinstance(node, str):
                for name in _STORE_USE.findall(node):
                    need(where, "Store", name, name in stores)
                for name in _REF_USE.findall(node):
                    need(where, "Ref", name, name in refs)
                for attr, call in _LABEL_USE.findall(node):
                    need(where, "spread label", attr or call, (attr or call) in labels)
            if not isinstance(node, dict):
                continue
            for tool in node.get("tools", []) if isinstance(node.get("tools"), list) else []:
                need(where, "Store", tool.split(":", 1)[1], tool.split(":", 1)[1] in stores)
            for key in ("record", "put"):
                if isinstance(node.get(key), dict):
                    need(where, "Store", node[key]["store"], node[key]["store"] in stores)
            if isinstance(node.get("copy"), dict):
                for end in (node["copy"]["from"], node["copy"]["to"]):
                    if isinstance(end, str) and end.startswith("ref/"):
                        need(where, "Ref", end[4:], end[4:] in refs)
            if isinstance(node.get("call"), dict):
                fn, _, op = node["call"]["fn"].partition(".")
                if fn != "evaluator":
                    need(where, "Function", fn, fn in ops)
                    if op and fn in ops:
                        need(where, f"op of {fn}", op, op in ops[fn])
            if isinstance(node.get("move"), dict):
                for label in node["move"].get("to", {}):
                    need(where, "spread label", label, label in labels)
        if doc["kind"] in ("Store", "Ref") and spec.get("per", "agent") != "agent":
            need(where, "spread label", spec["per"], spec["per"] in labels)
        if doc["kind"] == "Function" and "state" in spec:
            need(where, "Store", spec["state"]["store"], spec["state"]["store"] in stores)
        if doc["kind"] == "Swarm" and "scores" in spec:
            name = spec["scores"].removeprefix("store/")
            need(where, "Store", name, name in stores)
        if doc["kind"] == "Role":
            states = set(spec["states"])
            need(where, "state", spec["initial"], spec["initial"] in states)
            for state in spec["states"].values():
                for target in _state_targets(state):
                    need(where, "state", target, target in states)
            context = set(spec.get("context", {}))
            for node in _nodes(spec):
                if isinstance(node, dict) and isinstance(node.get("set"), dict):
                    context |= set(node["set"])
                if isinstance(node, dict) and isinstance(node.get("into"), str) and "." not in node["into"]:
                    context.add(node["into"])
            for node in _nodes(spec):
                if isinstance(node, str):
                    for key in _CONTEXT_USE.findall(node):
                        need(where, "context key", key, key in context)
    return sorted(set(found))


def entry(judge: Path):
    """Import a `judge/entry.py` the way c3 does: by its file, with its folder as the working place. Its `evaluate`
    then runs in the test process, so the signal recorder of conftest.py applies to the kill of the child's group."""
    spec = importlib.util.spec_from_file_location(f"entry_{uuid.uuid4().hex}", judge / "entry.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def assert_safe_group_kills(calls: list[tuple[str, int, int]], own_group: int) -> None:
    """Exactly one killpg, of a group id greater than 1 that is not our own, with SIGKILL."""
    assert len(calls) == 1, calls
    [(name, group, number)] = calls
    assert name == "killpg", calls
    assert group > 1 and group != own_group, calls
    assert number == signal.SIGKILL, calls
