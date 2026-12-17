import pytest

from c3_scaffold.blocks import ROWS
from c3_scaffold.compiler import compile_loop, default_settings, default_working_prompt
from c3_scaffold.model import ExperimentError
from helpers import dangling, docs_for, example_docs, normalise, pair_loops, settings_from_example

CASES = {"autoresearch": "karpathy", "openevolve": "openevolve", "coral": "coral"}

# The documents each example holds. This guards the comparison below: if `normalise` lost documents, the two sides
# could be equal while both are empty.
EXAMPLE_KEYS = {
    "autoresearch": {("Role", "researcher"), ("AgentSet", "researcher"), ("Store", "scores"), ("Ref", "last-kept"),
                     ("Swarm", "autoresearch")},
    "openevolve": {("Role", "mutator"), ("AgentSet", "mutator"), ("Store", "archive"), ("Store", "scores"),
                   ("Ref", "starter"), ("Function", "map-elites"), ("Function", "ring-migrants"),
                   ("Rule", "copy-best-to-next-island"), ("Swarm", "openevolve")},
    "coral": {("Role", "researcher"), ("AgentSet", "researcher"), ("Store", "scores"), ("Store", "notes"),
              ("Store", "skills"), ("Function", "best-recent"), ("Rule", "tidy-notes"),
              ("Rule", "move-to-weakest-group"), ("Swarm", "coral")},
}


def compiled(row: str, change: dict) -> list[dict]:
    """The row with `change` applied. The settings come from the unchanged row, so only the blocks differ."""
    return compile_loop(row, {**ROWS[row], **change}, default_settings(ROWS[row]), "starter",
                        parts=["evaluator.yaml"])


@pytest.mark.parametrize("example,row", CASES.items())
def test_row_reproduces_c3_example(example, row):
    settings, starter, call_with = settings_from_example(example)
    got = compile_loop(example, ROWS[row], settings, starter, parts=[], call_with=call_with)
    want = normalise(example_docs(example))
    assert set(want) == EXAMPLE_KEYS[example]
    assert normalise(got) == want


@pytest.mark.parametrize("row,base,change", [
    ("karpathy", {}, {"agents": 2}), ("karpathy", {"agents": 2}, {"groups": 2}), ("karpathy", {}, {"conversation": "fresh"}),
    ("karpathy", {}, {"kept_per": "agent"}), ("karpathy", {}, {"score_when": "submit"}), ("karpathy", {}, {"stop_after": 9}),
    ("karpathy", {}, {"start_from": "own_code", "keep": "all"}), ("karpathy", {}, {"sees": ["scores", "notes"]}),
    ("karpathy", {}, {"sees": []}), ("coral", {}, {"sees": ["scores", "notes"]}), ("coral", {}, {"groups": 3}),
    ("coral", {}, {"after_score": ["pivot", "tidy"]}), ("coral", {}, {"after_score": ["reflect", "tidy"]}),
    ("coral", {}, {"after_score": ["reflect", "pivot"]}), ("coral", {}, {"exchange": "none"}),
    ("openevolve", {}, {"exchange": "none"}), ("openevolve", {}, {"sees": ["parent"]}),
    ("openevolve", {}, {"stop_after": None}), ("openevolve", {}, {"conversation": "continue"}),
])
def test_every_block_changes_the_output(row, base, change):  # `base` holds what the change needs, so only `change` differs
    assert normalise(compiled(row, {**base, **change})) != normalise(compiled(row, base))


@pytest.mark.parametrize("row", ["karpathy", "openevolve", "coral"])
@pytest.mark.parametrize("score_when", ["submit", "turn_ends"])
def test_no_prompt_tells_the_agent_to_end_its_turn(row, score_when):
    prompt = default_working_prompt({**ROWS[row], "score_when": score_when}).lower()
    assert "submit" in prompt
    assert "end your turn" not in prompt and "end the turn" not in prompt


def test_default_prompt_names_only_what_the_agent_sees():
    prompt = default_working_prompt({**ROWS["openevolve"], "sees": ["parent"]})
    assert "{context.parent.objectives}" in prompt and "{context.inspirations}" not in prompt
    coral = default_working_prompt(ROWS["coral"])
    assert "Read the scores, notes and skills first." in coral and "Post a skill" in coral
    karpathy = default_working_prompt(ROWS["karpathy"])
    assert "Read the scores first." in karpathy and "{ref('last-kept').objectives}" in karpathy


def test_conflicting_blocks_are_refused():
    with pytest.raises(ExperimentError) as err:
        compiled("karpathy", {"keep": "all"})
    assert "start_from" in str(err.value) and "keep" in str(err.value)


def test_stop_counts_all_groups_when_scores_are_grouped():
    swarm = normalise(compiled("coral", {"stop_after": 9}))[("Swarm", "coral")]
    assert swarm["spec"]["stop"]["when"] == "size(store_all('scores')) >= 9"
    swarm = normalise(compiled("karpathy", {"stop_after": 9}))[("Swarm", "karpathy")]
    assert swarm["spec"]["stop"]["when"] == "size(store('scores')) >= 9"


def test_one_group_drops_the_exchange_rule():
    two = normalise(compiled("coral", {}))
    assert ("Rule", "move-to-weakest-group") in two and "spread" in two[("AgentSet", "researcher")]["spec"]
    one = normalise(compiled("coral", {"groups": 1}))
    assert ("Rule", "move-to-weakest-group") not in one and ("Function", "best-recent") not in one
    assert "spread" not in one[("AgentSet", "researcher")]["spec"]


def test_settings_may_leave_out_values_that_have_defaults():
    docs = normalise(compile_loop("k", ROWS["karpathy"], {"model": "m/x"}, "starter", parts=[]))
    assert docs[("AgentSet", "researcher")]["spec"]["template"]["model"] == "m/x"
    assert docs[("Swarm", "k")]["spec"]["limits"] == {"usd": 5, "minutes": 30}


def test_normalise_resolves_params_and_drops_descriptions():
    docs = [{"kind": "Rule", "metadata": {"name": "r"}, "spec": {"description": "x", "when": "a >= params.n",
                                                               "count": "=params.n"}},
            {"kind": "Swarm", "metadata": {"name": "s"}, "spec": {"params": {"n": 3}, "parts": ["p.yaml"]}}]
    assert normalise(docs) == {("Rule", "r"): {"kind": "Rule", "metadata": {"name": "r"},
                                               "spec": {"when": "a >= 3", "count": 3}},
                               ("Swarm", "s"): {"kind": "Swarm", "metadata": {"name": "s"}, "spec": {}}}


def test_last_kept_is_per_group_only_when_agents_are_spread_by_group():
    spread = normalise(compiled("karpathy", {"agents": 2, "groups": 2, "kept_per": "group"}))
    assert spread[("Ref", "last-kept")]["spec"] == {"per": "group", "initial": "starter"}
    one = normalise(compiled("karpathy", {"kept_per": "group"}))
    assert one[("Ref", "last-kept")]["spec"] == {"initial": "starter"}


def test_a_block_without_an_allowed_value_is_refused():
    with pytest.raises(ExperimentError, match="loop.groups"):
        compiled("karpathy", {"groups": None})


@pytest.mark.parametrize("example", CASES)
def test_dangling_accepts_the_c3_examples(example):
    assert dangling(example_docs(example)) == []


def test_every_allowed_pair_defines_what_it_uses():
    loops = pair_loops()
    assert len(loops) > 100
    failures = [(loop, found) for loop in loops if (found := dangling(docs_for(loop)))]
    assert failures == []


def _break(row: str, change) -> list[str]:
    docs = docs_for(ROWS[row])
    assert dangling(docs) == []
    docs = change(docs) or docs
    return dangling(docs)


def _doc(docs: list[dict], kind: str, name: str) -> dict:
    return next(d for d in docs if d["kind"] == kind and d["metadata"]["name"] == name)


def _drop_spread(docs):
    del _doc(docs, "AgentSet", "researcher")["spec"]["spread"]


def _drop_note(docs):
    _doc(docs, "Role", "researcher")["spec"]["states"]["working"]["run"]["after"]["submit"] = "scoring"


def _missing_state(docs):
    _doc(docs, "Role", "researcher")["spec"]["states"]["scoring"]["on"]["returned"][0]["then"] = "nowhere"


def _missing_op(docs):
    _doc(docs, "Role", "mutator")["spec"]["states"]["picking"]["do"][0]["call"]["fn"] = "map-elites.nothing"


def _rename_ref(docs):
    _doc(docs, "Ref", "last-kept")["metadata"]["name"] = "kept"


@pytest.mark.parametrize("row,change,words", [
    ("coral", lambda docs: [d for d in docs if d["metadata"]["name"] != "notes"], ("Store", "'notes'")),
    ("karpathy", _rename_ref, ("Ref", "'last-kept'")),
    ("coral", _drop_spread, ("spread label", "'group'")),
    ("coral", _drop_note, ("context key", "'note'")),
    ("karpathy", _missing_state, ("state", "'nowhere'")),
    ("openevolve", _missing_op, ("op of map-elites", "'nothing'")),
])
def test_dangling_finds_each_kind(row, change, words):
    found = _break(row, change)
    assert any(all(w in sentence for w in words) for sentence in found), found
