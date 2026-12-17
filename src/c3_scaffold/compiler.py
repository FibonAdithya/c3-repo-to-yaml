"""Compile loop blocks and settings to c3's YAML documents.

Block values, never framework names, choose each piece of the output. With the three rows of `blocks.ROWS` the result
equals c3's own `autoresearch`, `openevolve` and `coral` examples once params are resolved.
"""
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from c3_scaffold.blocks import BLOCKS, check_value, conflicts, effective_exchange
from c3_scaffold.model import ExperimentError

STORES = ("scores", "notes", "skills")   # the values of `sees` that are Stores, in tool order
FEATURES = ["code_length", "score"]      # the MAP-Elites niches are always code length and score
REFLECTING_PROMPT = ("Your change scored {event.value.objectives} (your best: "
                     "{best('scores', {'agent': self.id}).objectives}). "
                     "Post one short note to your group's notes on what it taught you.")


@dataclass(frozen=True)
class _Shape:
    """Facts about the loop that several documents need."""
    role: str      # "mutator" or "researcher"
    start: str     # the state a loop goes back to: "picking" or "working"
    work: str      # the state where the agent works: "mutating" or "working"
    label: str     # the spread label: "island" or "group"
    spread: bool
    exchange: str  # the exchange after `effective_exchange`


class _Params:
    """Collects the Swarm's params as the documents refer to them."""

    def __init__(self) -> None:
        self.values: dict[str, Any] = {}

    def ref(self, name: str, value: Any) -> str:
        self.values[name] = value
        return f"=params.{name}"

    def expr(self, name: str, value: Any) -> str:
        self.values[name] = value
        return f"params.{name}"


def _shape(loop: dict[str, Any]) -> _Shape:
    sampled = loop["start_from"] == "archive_sample"
    niches = loop["keep"] == "best_per_niche"
    return _Shape(role="mutator" if sampled else "researcher", start="picking" if sampled else "working",
                  work="mutating" if sampled else "working", label="island" if niches else "group",
                  spread=loop["groups"] > 1 or niches, exchange=effective_exchange(loop))


def _per_group(shape: _Shape) -> bool:
    """Stores the agents read are shared within a group only when the agents are spread by `group`."""
    return shape.spread and shape.label == "group"


def default_working_prompt(loop: dict[str, Any]) -> str:
    sees = loop["sees"]
    sentences = ["Read TASK.md first."]
    if loop["start_from"] == "last_kept":
        sentences.append("Your last kept version scored {ref('last-kept').objectives}.")
    elif loop["start_from"] == "archive_sample":
        improve = "Improve the program in your workspace"
        if "parent" in sees:
            improve += " (it scored {context.parent.objectives}; errors and feedback: {context.parent.feedback})"
        sentences.append(improve + ".")
        if "inspirations" in sees:
            sentences.append("Other strong programs on your island: {context.inspirations}.")
    else:
        sentences.append("Keep improving the program in your workspace.")
    read = [s for s in STORES if s in sees]
    if read:
        names = read[0] if len(read) == 1 else ", ".join(read[:-1]) + " and " + read[-1]
        sentences.append(f"Read the {names} first.")
    if "skills" in sees:
        sentences.append("Post a skill when you find a reusable one.")
    sentences.append("Submit when you think a change is better." if loop["score_when"] == "submit"
                     else "Make one change, then submit it.")
    return " ".join(sentences)


def default_settings(loop: dict[str, Any]) -> dict[str, Any]:
    """Every setting, with the values of c3's examples."""
    return {
        "model": "openai/gpt-6-luna", "usd": 5, "minutes": 30,
        "turn_minutes": 5 if loop["start_from"] == "archive_sample" else 15,
        "reflect_minutes": 3, "exploit": 0.7, "inspirations": 2, "bins": 6,
        "every": 20 if loop["exchange"] == "copy_best_to_next" else 8,
        "window": 20, "movers": 2, "pivot_after": 3, "tidy_every": 10,
        "working_prompt": default_working_prompt(loop), "reflecting_prompt": REFLECTING_PROMPT,
    }


# --- Role ---------------------------------------------------------------------------------------------------------

_STARTER_PARENT = "none: the archive is still empty, so this is the starter"


def _context(loop: dict[str, Any]) -> dict[str, Any]:
    context: dict[str, Any] = {}
    if "parent" in loop["sees"]:
        context["parent"] = {"score": "none", "objectives": "none", "feedback": _STARTER_PARENT}
    if "inspirations" in loop["sees"]:
        context["inspirations"] = []
    return context


def _picking_state(loop: dict[str, Any], s: dict[str, Any], shape: _Shape, p: _Params) -> dict[str, Any]:
    sees = loop["sees"]
    k = p.ref("inspirations", s["inspirations"]) if "inspirations" in sees else 0
    actions: list[dict] = []
    if "parent" in sees:
        actions.append({"set": {"parent": (
            "=context.pick.parent != null ? context.pick.parent : {'score': ref('starter').score, "
            f"'objectives': ref('starter').objectives, 'feedback': '{_STARTER_PARENT}'}}")}})
    actions.append({"copy": {"from": "=context.pick.parent != null ? context.pick.parent.version : "
                                     "ref('starter').version", "to": "workspace"}})
    if "inspirations" in sees:
        actions.append({"set": {"inspirations": "=context.pick.inspirations.map(i, {'score': score_text(i), "
                                                "'errors': i.feedback, 'code': code(i.version)})"}})
    return {"do": [{"call": {"fn": "map-elites.sample", "with": {"exploit": p.ref("exploit", s["exploit"]), "k": k},
                             "into": "pick"}}],
            "on": {"returned": {"do": actions, "then": shape.work}, "failed": shape.work}}


def _uses_note(loop: dict[str, Any]) -> bool:
    """The agent's submit note is written to the scores when every attempt or the kept-or-discarded result is."""
    return loop["keep"] in ("if_better", "all")


def _work_state(loop: dict[str, Any], s: dict[str, Any], shape: _Shape, p: _Params) -> dict[str, Any]:
    sees, after = loop["sees"], loop["after_score"]
    tools = [f"read:{name}" for name in STORES if name in sees]
    if "notes" in sees and "reflect" not in after:
        tools.append("post:notes")
    if "skills" in sees:
        tools.append("post:skills")
    run: dict[str, Any] = {"instruct": p.ref(f"{shape.work}_prompt", s["working_prompt"])}
    if tools:
        run["tools"] = tools
    run["limit"] = {"minutes": p.ref("turn_minutes", s["turn_minutes"])}
    to_scoring = {"do": [{"set": {"note": "=event.note"}}], "then": "scoring"} if _uses_note(loop) else "scoring"
    if loop["score_when"] == "submit":
        run["after"] = {"submit": to_scoring, "otherwise": shape.start}
    else:   # turn_ends: a submit and a timeout are scored, a turn that ends with done or error is not
        run["after"] = {"done": shape.start, "error": shape.start, "otherwise": to_scoring}
    return {"run": run}


def _put(text: str) -> dict[str, Any]:
    return {"put": {"store": "scores", "item": {
        "version": "=event.value.version", "score": "=event.value.score", "objectives": "=event.value.objectives",
        "agent": "=self.id", "text": "{event.value.objectives} " + text + ": {context.note}"}}}


def _insert_with(item: Any, s: dict[str, Any], p: _Params) -> dict[str, Any]:
    return {"item": item, "features": list(FEATURES), "bins": p.ref("bins", [s["bins"], s["bins"]])}


def _scoring_state(loop: dict[str, Any], s: dict[str, Any], shape: _Shape, p: _Params,
                   call_with: dict | None) -> dict[str, Any]:
    keep, after = loop["keep"], loop["after_score"]
    call: dict[str, Any] = {"fn": "evaluator"}
    if call_with is not None:
        call["with"] = p.ref("evaluator_inputs", call_with)
    if keep == "all":
        call["record"] = {"store": "scores", "item": {"agent": "=self.id", "note": "=context.note"}}
    elif keep == "best_per_niche":
        call["record"] = {"store": "scores", "item": {"agent": "=self.id", shape.label: f"=self.labels.{shape.label}"}}

    then = "reflecting" if "reflect" in after else shape.start
    tell = []
    if "pivot" in after:
        since = "since_best('scores', {'agent': self.id})"
        tell.append({"tell": "You have not beaten your best score in {" + since + "} attempts: "
                             "try a different approach.",
                     "when": f"{since} >= {p.expr('pivot_after', s['pivot_after'])}"})
    returned: Any
    if keep == "if_better":
        returned = [
            {"when": "dominates(event.value, ref('last-kept'))",
             "do": [_put("kept"), {"copy": {"from": "workspace", "to": "ref/last-kept"}}, *tell], "then": then},
            {"do": [_put("discarded"), {"copy": {"from": "ref/last-kept", "to": "workspace"}}, *tell], "then": then},
        ]
    elif keep == "best_per_niche":
        item = {"version": "=event.value.version", "score": "=event.value.score",
                "objectives": "=event.value.objectives", "feedback": "=event.value.feedback",
                "code_length": "=size(code(event.value.version))", shape.label: f"=self.labels.{shape.label}"}
        returned = {"do": [{"call": {"fn": "map-elites.insert", "with": _insert_with(item, s, p)}}, *tell],
                    "then": then}
    else:
        returned = {"do": tell, "then": then} if tell else then
    return {"do": [{"call": call}], "on": {"returned": returned, "failed": shape.start}}


def _reflecting_state(s: dict[str, Any], shape: _Shape, p: _Params) -> dict[str, Any]:
    return {"run": {"instruct": p.ref("reflecting_prompt", s["reflecting_prompt"]), "tools": ["read:notes", "post:notes"],
                    "workspace": "none", "limit": {"minutes": p.ref("reflect_minutes", s["reflect_minutes"])},
                    "after": {"otherwise": shape.start}}}


def _role(loop: dict[str, Any], s: dict[str, Any], shape: _Shape, p: _Params, call_with: dict | None) -> dict:
    spec: dict[str, Any] = {"initial": shape.start}
    context = _context(loop)
    if context:
        spec["context"] = context
    states: dict[str, Any] = {}
    if loop["start_from"] == "archive_sample":
        states["picking"] = _picking_state(loop, s, shape, p)
    states[shape.work] = _work_state(loop, s, shape, p)
    states["scoring"] = _scoring_state(loop, s, shape, p, call_with)
    if "reflect" in loop["after_score"]:
        states["reflecting"] = _reflecting_state(s, shape, p)
    spec["states"] = states
    return {"kind": "Role", "metadata": {"name": shape.role}, "spec": spec}


# --- AgentSet, Stores, Refs ---------------------------------------------------------------------------------------

def _agent_set(loop: dict[str, Any], s: dict[str, Any], shape: _Shape, starter: str, p: _Params) -> dict:
    spec: dict[str, Any] = {"role": shape.role, "replicas": p.ref("agents", loop["agents"])}
    if shape.spread:
        spec["spread"] = {"label": shape.label, "count": p.ref("groups", loop["groups"])}
    template: dict[str, Any] = {"model": p.ref("model", s["model"])}
    if loop["conversation"] == "fresh":
        template["conversation"] = "fresh"
    template["starter"] = p.ref("starter", starter)
    spec["template"] = template
    return {"kind": "AgentSet", "metadata": {"name": shape.role}, "spec": spec}


def _stores(loop: dict[str, Any], shape: _Shape) -> list[dict]:
    docs = []
    if loop["keep"] == "best_per_niche":
        docs.append({"kind": "Store", "metadata": {"name": "archive"},
                     "spec": {"type": "collection", "per": shape.label}})
    for name in STORES:
        if name == "scores" or name in loop["sees"]:
            spec = {"type": "log"}
            if name in loop["sees"] and _per_group(shape):
                spec["per"] = "group"
            docs.append({"kind": "Store", "metadata": {"name": name}, "spec": spec})
    return docs


def _refs(loop: dict[str, Any], shape: _Shape) -> list[dict]:
    docs = []
    if loop["keep"] == "if_better":
        spec = {"initial": "starter"}
        # Without a `group` label all agents are one group, so a version kept per group is kept for the whole run.
        if loop["kept_per"] == "agent" or (loop["kept_per"] == "group" and _per_group(shape)):
            spec = {"per": loop["kept_per"], **spec}
        docs.append({"kind": "Ref", "metadata": {"name": "last-kept"}, "spec": spec})
    if loop["keep"] == "best_per_niche":
        docs.append({"kind": "Ref", "metadata": {"name": "starter"}, "spec": {"initial": "starter"}})
    return docs


# --- Functions and Rules ------------------------------------------------------------------------------------------

_MAP_ELITES = {"kind": "Function", "metadata": {"name": "map-elites"}, "spec": {
    "image": "python:3.12", "state": {"store": "archive"}, "ops": {
        "insert": {"entrypoint": "functions/map_elites.py:insert",
                   "inputs": {"item": "map", "features": "list", "bins": "list"}, "outputs": {"kept": "boolean"}},
        "sample": {"entrypoint": "functions/map_elites.py:sample", "readOnly": True,
                   "inputs": {"exploit": "number", "k": "number"},
                   "outputs": {"parent": "any", "inspirations": "list"}}}}}
_RING_MIGRANTS = {"kind": "Function", "metadata": {"name": "ring-migrants"}, "spec": {
    "image": "python:3.12", "entrypoint": "functions/islands.py:ring_migrants",
    "inputs": {"archive": "list", "islands": "number", "k": "number"}, "outputs": {"migrants": "list"}}}
_BEST_RECENT = {"kind": "Function", "metadata": {"name": "best-recent"}, "spec": {
    "image": "python:3.12", "entrypoint": "recent.py:best_recent",
    "inputs": {"scores": "list", "among": "list", "window": "number", "k": "number"}, "outputs": {"agents": "list"}}}
_TIDY_TEXT = "Before you go on: tidy your group's notes (merge repeats, drop outdated ones) and post the tidy version."


def _functions(loop: dict[str, Any], shape: _Shape) -> list[dict]:
    docs = []
    if loop["keep"] == "best_per_niche":
        docs.append(_MAP_ELITES)
    if shape.exchange == "copy_best_to_next":
        docs.append(_RING_MIGRANTS)
    if shape.exchange == "move_agents_to_weakest":
        docs.append(_BEST_RECENT)
    return deepcopy(docs)


def _on_scores(count: str) -> dict[str, Any]:
    return {"event": "posted", "where": "event.store == 'scores'", "count": count}


def _rules(loop: dict[str, Any], s: dict[str, Any], shape: _Shape, p: _Params) -> list[dict]:
    docs = []
    if "tidy" in loop["after_score"]:
        docs.append({"kind": "Rule", "metadata": {"name": "tidy-notes"}, "spec": {
            "on": _on_scores(p.ref("tidy_every", s["tidy_every"])),
            "do": [{"tell": {"to": "=event.agent", "text": _TIDY_TEXT}}]}})
    if shape.exchange == "copy_best_to_next":
        insert = {"fn": "map-elites.insert", "part": f"=m.{shape.label}", "with": _insert_with("=m", s, p)}
        docs.append({"kind": "Rule", "metadata": {"name": "copy-best-to-next-island"}, "spec": {
            "on": _on_scores(p.ref("migrate_every", s["every"])),
            "do": [{"call": {"fn": "ring-migrants",
                             "with": {"archive": "=store_all('archive')", "islands": p.ref("groups", loop["groups"]),
                                      "k": 1},
                             "into": "swarm.ring",
                             "do": [{"call": insert, "each": "swarm.ring.migrants", "as": "m"}]}}]}})
    if shape.exchange == "move_agents_to_weakest":
        label = shape.label
        docs.append({"kind": "Rule", "metadata": {"name": "move-to-weakest-group"}, "spec": {
            "on": _on_scores(p.ref("move_every", s["every"])),
            "when": f"size(labels('{label}')) > 1",
            "do": [{"call": {"fn": "best-recent", "with": {
                "scores": "=store_all('scores')",
                "among": f"=agents().filter(a, a.labels.{label} != weakest('{label}')).map(a, a.id)",
                "window": p.ref("recent_attempts", s["window"]), "k": p.ref("movers", s["movers"])},
                "into": "swarm.movers",
                "do": [{"move": {"select": "=swarm.movers.agents", "to": {label: f"=weakest('{label}')"}}}]}}]}})
    return docs


# --- Swarm --------------------------------------------------------------------------------------------------------

def _swarm(name: str, loop: dict[str, Any], s: dict[str, Any], shape: _Shape, parts: list[str], p: _Params) -> dict:
    stop = None
    if loop["stop_after"] is not None:
        scores_grouped = "scores" in loop["sees"] and _per_group(shape)
        size = "store_all" if scores_grouped else "store"
        stop = {"when": f"size({size}('scores')) >= {p.expr('attempts', loop['stop_after'])}"}
    spec: dict[str, Any] = {"parts": list(parts), "limits": {"usd": s["usd"], "minutes": s["minutes"]},
                            "params": dict(p.values), "scores": "store/scores"}
    if stop is not None:
        spec["stop"] = stop
    return {"kind": "Swarm", "metadata": {"name": name}, "spec": spec}


def compile_loop(name: str, loop: dict[str, Any], settings: dict[str, Any], starter: str,
                 parts: list[str], call_with: dict | None = None) -> list[dict]:
    """The c3 documents of one loop: Role, AgentSet, Stores, Refs, Functions, Rules and the Swarm.

    Settings that are left out take their values from `default_settings`. Raises ExperimentError when blocks conflict.
    """
    missing = [b for b in BLOCKS if b not in loop]
    if missing:
        raise ExperimentError(f"loop has no value for: {', '.join(missing)}.")
    for block in BLOCKS:
        problem = check_value(block, loop[block])
        if problem is not None:
            raise ExperimentError(f"loop.{block} is {loop[block]!r}; allowed: {problem}.")
    found = conflicts(loop)
    if found:
        raise ExperimentError(" ".join(found))
    s = {**default_settings(loop), **settings}
    shape, p = _shape(loop), _Params()
    p.ref("model", s["model"])          # model and starter come first in the written params
    p.ref("starter", starter)
    docs = [_role(loop, s, shape, p, call_with), _agent_set(loop, s, shape, starter, p),
            *_stores(loop, shape), *_refs(loop, shape), *_functions(loop, shape), *_rules(loop, s, shape, p)]
    return docs + [_swarm(name, loop, s, shape, parts, p)]
