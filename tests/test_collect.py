"""collect decides from a file's size and its first block before it reads the rest, so a large binary file in the
task folder costs no memory."""
import os
import tracemalloc
from pathlib import Path

from c3_scaffold import collect as collect_module
from c3_scaffold.collect import MAX_BYTES, NOT_TEXT, collect

SPARSE_BYTES = 300 * 1024 * 1024


def peak_while(run) -> tuple[object, int]:
    tracemalloc.start()
    try:
        result = run()
        return result, tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def test_a_file_above_the_upload_limit_is_left_out_without_being_read(tmp_path, monkeypatch):
    task = tmp_path / "task"
    (task / "checkpoints").mkdir(parents=True)
    (task / "train.py").write_text("x = 1\n")
    with open(task / "checkpoints" / "model.pt", "wb") as handle:
        handle.truncate(SPARSE_BYTES)               # sparse: no disk space, but its size is 300 MB
    opened: list[str] = []
    real_open = open

    def watching_open(file, *args, **kwargs):
        opened.append(os.fspath(file))
        return real_open(file, *args, **kwargs)
    monkeypatch.setattr("builtins.open", watching_open)
    (kept, left), peak = peak_while(lambda: collect(task, tmp_path))
    assert list(kept) == ["train.py"]
    [entry] = left
    assert entry.startswith("`task/checkpoints/model.pt`: ") and "10 MB" in entry and f"{SPARSE_BYTES:,}" in entry
    assert not [f for f in opened if f.endswith("model.pt")]
    assert peak < 5_000_000, peak


def test_a_file_with_a_nul_in_its_first_block_is_not_read_to_the_end(tmp_path):
    task = tmp_path / "task"
    task.mkdir()
    size = MAX_BYTES - 1000                         # below the limit, so only the first block decides
    with open(task / "blob.bin", "wb") as handle:
        handle.write(b"\x00binary")
        handle.truncate(size)
    (kept, left), peak = peak_while(lambda: collect(task, tmp_path))
    assert kept == {} and left == [f"`task/blob.bin`: {NOT_TEXT}"]
    assert peak < size // 4, peak


def test_text_below_the_limit_is_still_copied_whole(tmp_path):
    task = tmp_path / "task"
    task.mkdir()
    text = ("y = 2\n" * 30000).encode()             # longer than the first block
    (task / "big.py").write_bytes(text)
    kept, left = collect(task, tmp_path)
    assert kept == {"big.py": text} and left == []
    assert len(text) > collect_module.FIRST_BLOCK
