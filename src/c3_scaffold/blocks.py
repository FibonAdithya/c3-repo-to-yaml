"""The loop blocks: allowed values, the three framework rows and the rules that tie values together."""
from copy import deepcopy
from typing import Any

# A tuple holds the allowed values. `int` means an integer of at least 1.
BLOCKS: dict[str, tuple | type] = {
    "agents": int,
    "groups": int,
    "conversation": ("continue", "fresh"),
    "start_from": ("last_kept", "own_code", "archive_sample"),
    "keep": ("if_better", "all", "best_per_niche"),
    "kept_per": ("run", "group", "agent", None),
    "sees": ("scores", "parent", "inspirations", "notes", "skills"),
    "after_score": ("reflect", "pivot", "tidy"),
    "exchange": ("none", "copy_best_to_next", "move_agents_to_weakest"),
    "stop_after": int,
    "score_when": ("submit", "turn_ends"),
}
LIST_BLOCKS = ("sees", "after_score")   # these hold a list of values from the tuple
OPTIONAL_INT_BLOCKS = ("stop_after",)   # these may also be None

ROWS: dict[str, dict[str, Any]] = {
    "karpathy": {
        "agents": 1, "groups": 1, "conversation": "continue", "start_from": "last_kept", "keep": "if_better",
        "kept_per": "run", "sees": ["scores"], "after_score": [], "exchange": "none", "stop_after": None,
        "score_when": "turn_ends",
    },
    "openevolve": {
        "agents": 4, "groups": 2, "conversation": "fresh", "start_from": "archive_sample", "keep": "best_per_niche",
        "kept_per": "group", "sees": ["parent", "inspirations"], "after_score": [], "exchange": "copy_best_to_next",
        "stop_after": 400, "score_when": "submit",
    },
    "coral": {
        "agents": 4, "groups": 2, "conversation": "continue", "start_from": "own_code", "keep": "all",
        "kept_per": None, "sees": ["scores", "notes", "skills"], "after_score": ["reflect", "pivot", "tidy"],
        "exchange": "move_agents_to_weakest", "stop_after": None, "score_when": "submit",
    },
}


def row(name: str) -> dict[str, Any]:
    """A copy of one row, safe to edit."""
    return deepcopy(ROWS[name])


def _is_count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def check_value(block: str, value: Any) -> str | None:
    """Return None when `value` is allowed for `block`, else a description of what is allowed."""
    allowed = BLOCKS[block]
    if allowed is int:
        if block in OPTIONAL_INT_BLOCKS and value is None:
            return None
        return None if _is_count(value) else f"an integer of at least 1{' or null' if block in OPTIONAL_INT_BLOCKS else ''}"
    names = ", ".join("null" if a is None else a for a in allowed)
    if block in LIST_BLOCKS:
        ok = isinstance(value, list) and all(v in allowed for v in value)
        return None if ok else f"a list of: {names}"
    return None if value in allowed else f"one of: {names}"


def effective_exchange(loop: dict[str, Any]) -> str:
    """An exchange moves work between groups, so with fewer than two groups it is off."""
    groups = loop.get("groups")
    if not _is_count(groups) or groups < 2:
        return "none"
    return loop.get("exchange", "none")


def conflicts(loop: dict[str, Any]) -> list[str]:
    """One sentence per broken rule. Each sentence names both values or blocks involved."""
    start, keep, kept_per = loop.get("start_from"), loop.get("keep"), loop.get("kept_per")
    sees, after = loop.get("sees") or [], loop.get("after_score") or []
    found: list[str] = []

    if start == "archive_sample" and keep != "best_per_niche":
        found.append(f"start_from archive_sample needs keep best_per_niche, but keep is {keep}.")
    if keep == "best_per_niche" and start != "archive_sample":
        found.append(f"keep best_per_niche needs start_from archive_sample, but start_from is {start}.")
    for name in ("parent", "inspirations"):
        if name in sees and not (start == "archive_sample" and keep == "best_per_niche"):
            found.append(f"sees {name} needs start_from archive_sample and keep best_per_niche, "
                         f"but start_from is {start} and keep is {keep}.")
    if start == "last_kept" and keep != "if_better":
        found.append(f"start_from last_kept needs keep if_better, but keep is {keep}.")
    if keep == "if_better" and start != "last_kept":
        found.append(f"keep if_better needs start_from last_kept, but start_from is {start}.")
    if start == "own_code" and keep != "all":
        found.append(f"start_from own_code needs keep all, but keep is {keep}.")
    if keep == "if_better" and kept_per is None:
        found.append("keep if_better needs a kept_per (run, group or agent), but kept_per is not used.")
    if keep == "best_per_niche" and kept_per != "group":
        found.append(f"keep best_per_niche needs kept_per group, but kept_per is {kept_per}.")
    if loop.get("exchange") == "copy_best_to_next" and keep != "best_per_niche":
        found.append(f"exchange copy_best_to_next needs keep best_per_niche, but keep is {keep}.")
    for name in ("reflect", "tidy"):
        if name in after and "notes" not in sees:
            found.append(f"after_score {name} needs sees notes, but sees is {', '.join(sees) or 'empty'}.")
    if "pivot" in after and "scores" not in sees:
        found.append(f"after_score pivot needs sees scores, but sees is {', '.join(sees) or 'empty'}.")
    agents, groups = loop.get("agents"), loop.get("groups")
    if _is_count(agents) and _is_count(groups) and agents < groups:
        found.append(f"agents is {agents} but groups is {groups}: a group without an agent is never worked on.")
    return found
