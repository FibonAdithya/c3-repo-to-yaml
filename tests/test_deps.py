import shlex
from pathlib import Path

import pytest

from c3_scaffold.deps import dockerfile, python_dependencies


def write(base: Path, files: dict[str, str | bytes]) -> Path:
    for name, content in files.items():
        p = base / name
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            p.write_bytes(content)
        else:
            p.write_text(content, encoding="utf-8")
    return base


def test_imports_are_inferred_and_mapped(tmp_path):
    write(tmp_path, {"main.py": "import cv2, os\nimport helper\nfrom . import sibling\n", "helper.py": "x = 1\n"})
    f = python_dependencies(tmp_path, [Path("main.py")])
    assert (f.value, f.status) == (["opencv-python"], "inferred")
    assert "main.py:1" in f.why


def test_local_package_folder_is_not_a_dependency(tmp_path):
    write(tmp_path, {"src/main.py": "import mylib\nimport numpy as np\nfrom sklearn import svm\n",
                     "src/mylib/__init__.py": ""})
    f = python_dependencies(tmp_path, [Path("src/main.py")])
    assert f.value == ["numpy", "scikit-learn"]


def test_openevolve_import_adds_openevolve(tmp_path):
    write(tmp_path, {"evaluator.py": "from openevolve.evaluation_result import EvaluationResult\nimport json\n"})
    assert python_dependencies(tmp_path, [Path("evaluator.py")]).value == ["openevolve"]


def test_requirements_are_read_as_written(tmp_path):
    write(tmp_path, {"requirements.txt": "# tools\nnumpy>=1.22  # fast\n\nscipy\n", "main.py": "import cv2\n"})
    f = python_dependencies(tmp_path, [Path("main.py")])
    assert (f.value, f.status, f.source) == (["numpy>=1.22", "scipy"], "read", "requirements.txt:2")


def test_requirements_source_is_relative_to_root(tmp_path):
    write(tmp_path, {"t/requirements.txt": "scipy\n"})
    assert python_dependencies(tmp_path / "t", [], root=tmp_path).source == "t/requirements.txt:1"


@pytest.mark.parametrize("line", ["-r other.txt", "-e ./pkg", "git+https://github.com/a/b", "https://x.org/p.whl"])
def test_requirement_lines_we_cannot_read_are_unresolved(tmp_path, line):
    write(tmp_path, {"requirements.txt": f"scipy\n{line}\n"})
    f = python_dependencies(tmp_path, [])
    assert f.status == "unresolved" and line in f.why


def test_pyproject_dependencies_are_read(tmp_path):
    write(tmp_path, {"pyproject.toml": '[project]\nname = "x"\ndependencies = [\n  "torch>=2",\n  "numpy",\n]\n'})
    f = python_dependencies(tmp_path, [])
    assert (f.value, f.status, f.source) == (["torch>=2", "numpy"], "read", "pyproject.toml:3")


def test_file_that_does_not_parse_is_unresolved(tmp_path):
    write(tmp_path, {"main.py": "def broken(:\n"})
    f = python_dependencies(tmp_path, [Path("main.py")])
    assert f.status == "unresolved" and "main.py" in f.why


def test_no_imports_gives_an_empty_list(tmp_path):
    write(tmp_path, {"main.py": "import os\n"})
    f = python_dependencies(tmp_path, [Path("main.py")])
    assert (f.value, f.status) == ([], "inferred")


def test_no_dependencies_needs_no_dockerfile():
    assert dockerfile([]) is None


def test_dockerfile_quotes_each_requirement():
    text = dockerfile(["numpy>=1.22", "scipy"])
    assert text.startswith("FROM python:3.12-slim-bookworm\n")
    run = next(line for line in text.splitlines() if line.startswith("RUN "))
    assert shlex.split(run[4:]) == ["pip", "install", "--no-cache-dir", "numpy>=1.22", "scipy"]


@pytest.mark.parametrize("kwargs", [{"coral": True}, {"project": True}, {"prepare": "python prepare.py"},
                                    {"files": ["a.txt"]}])
def test_dockerfile_options_of_later_tasks_are_not_built(kwargs):
    with pytest.raises(NotImplementedError):
        dockerfile(["scipy"], **kwargs)


def test_openevolve_import_is_added_to_requirements(tmp_path):
    write(tmp_path, {"requirements.txt": "scipy\n",
                     "evaluator.py": "import os\nfrom openevolve.evaluation_result import EvaluationResult\n"})
    f = python_dependencies(tmp_path, [Path("evaluator.py")])
    assert (f.value, f.status) == (["scipy", "openevolve"], "inferred")
    assert "evaluator.py:2" in f.why and f.source == "requirements.txt:1"


def test_openevolve_already_required_is_not_added_twice(tmp_path):
    write(tmp_path, {"requirements.txt": "OpenEvolve>=0.2\n", "evaluator.py": "import openevolve\n"})
    f = python_dependencies(tmp_path, [Path("evaluator.py")])
    assert (f.value, f.status) == (["OpenEvolve>=0.2"], "read")
