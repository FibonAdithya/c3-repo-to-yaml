"""The framework registry: one module per framework, and no framework name in the generic modules."""
from pathlib import Path

import pytest

import c3_scaffold
from c3_scaffold.frameworks import FRAMEWORKS, get
from c3_scaffold.model import ExperimentError

PACKAGE = Path(c3_scaffold.__file__).parent


def test_registry_names():
    assert sorted(FRAMEWORKS) == ["coral", "karpathy", "openevolve"]
    for key, framework in FRAMEWORKS.items():
        assert framework.name == key


def test_unknown_framework_is_one_line():
    with pytest.raises(ExperimentError) as err:
        get("made-up-framework")
    message = str(err.value)
    assert "made-up-framework" in message and "\n" not in message


def test_no_framework_name_outside_its_module():
    for module in ("writer.py", "check.py", "report.py"):
        text = (PACKAGE / module).read_text(encoding="utf-8").lower()
        for name in ("openevolve", "karpathy", "coral"):
            assert name not in text, f"{module} names {name}"


def test_every_framework_has_its_adapter_file():
    for framework in FRAMEWORKS.values():
        assert (PACKAGE / "adapters" / framework.adapter).is_file(), framework.adapter
