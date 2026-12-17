import pytest

from c3_scaffold.blocks import ROWS, conflicts, effective_exchange


@pytest.mark.parametrize("name", ["karpathy", "openevolve", "coral"])
def test_rows_have_no_conflicts(name):
    assert conflicts(ROWS[name]) == []


@pytest.mark.parametrize("row,change,words", [
    ("karpathy", {"start_from": "own_code"}, ("own_code", "all")),
    ("karpathy", {"keep": "all"}, ("last_kept", "if_better")),
    ("karpathy", {"sees": ["scores", "parent"]}, ("parent", "archive_sample")),
    ("karpathy", {"after_score": ["reflect"]}, ("reflect", "notes")),
    ("openevolve", {"kept_per": "run"}, ("best_per_niche", "group")),
    ("coral", {"exchange": "copy_best_to_next"}, ("copy_best_to_next", "best_per_niche")),
    ("coral", {"sees": ["notes", "skills"]}, ("pivot", "scores")),
    ("karpathy", {"kept_per": None}, ("if_better", "kept_per")),
    ("karpathy", {"groups": 2}, ("agents", "groups")),
])
def test_conflicts_name_both_blocks(row, change, words):
    found = conflicts({**ROWS[row], **change})
    assert any(all(w in sentence for w in words) for sentence in found)


def test_exchange_is_off_with_one_group():
    assert effective_exchange({**ROWS["coral"], "groups": 1}) == "none"
    assert effective_exchange(ROWS["coral"]) == "move_agents_to_weakest"


def test_kept_per_is_ignored_when_everything_is_kept():
    assert ROWS["coral"]["keep"] == "all"
    assert conflicts({**ROWS["coral"], "kept_per": "run"}) == []


def test_rows_hold_the_concrete_numbers():
    assert (ROWS["karpathy"]["agents"], ROWS["karpathy"]["groups"], ROWS["karpathy"]["stop_after"]) == (1, 1, None)
    assert (ROWS["openevolve"]["agents"], ROWS["openevolve"]["groups"], ROWS["openevolve"]["stop_after"]) == (4, 2, 400)
    assert (ROWS["coral"]["agents"], ROWS["coral"]["groups"], ROWS["coral"]["stop_after"]) == (4, 2, None)
    assert ROWS["coral"]["kept_per"] is None
    assert ROWS["karpathy"]["after_score"] == [] and ROWS["coral"]["after_score"] == ["reflect", "pivot", "tidy"]


def test_rows_do_not_share_lists():
    ROWS["karpathy"]["sees"].append("x")
    try:
        assert "x" not in ROWS["openevolve"]["sees"]
    finally:
        ROWS["karpathy"]["sees"].remove("x")
