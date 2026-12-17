import yaml

from c3_scaffold.yamlio import dump_all, load_all


def test_on_key_survives_round_trip():
    text = 'kind: Rule\nspec:\n  on:\n    event: posted\n'
    docs = load_all(text)
    assert docs[0]["spec"] == {"on": {"event": "posted"}}
    assert load_all(dump_all(docs)) == docs


def test_dumped_on_key_is_a_string_for_yaml_1_1_readers():
    assert yaml.safe_load(dump_all([{"on": 1}])) == {"on": 1}


def test_true_and_false_are_still_booleans_but_yes_and_off_are_strings():
    assert load_all("a: true\nb: false\nc: yes\nd: off\n") == [{"a": True, "b": False, "c": "yes", "d": "off"}]


def test_dump_keeps_key_order_and_writes_multiline_strings_as_blocks():
    out = dump_all([{"zebra": "one\ntwo\n", "apple": 1}], header="# header\n")
    assert out.startswith("# header\n")
    assert out.index("zebra") < out.index("apple")
    assert "zebra: |" in out
    assert load_all(out) == [{"zebra": "one\ntwo\n", "apple": 1}]


def test_several_documents_round_trip():
    docs = [{"a": 1}, {"b": {"on": [1, 2]}}]
    assert load_all(dump_all(docs)) == docs
