"""Which repo files the swarm folder may hold. These are the writer's rules, in one place: `write_folder` copies what
`collect` keeps, and a reader that must know which task files c3 cannot get asks `left_out`.

We copy text files only, never follow a symbolic link, and leave out what c3 itself refuses or drops.
"""
import os
import stat
from fnmatch import fnmatchcase
from pathlib import Path

# What `c3 swarm start` leaves out (c3 docs, "Launch a Swarm"). Names are compared in lower case.
CREDENTIAL_FILES = (".env", ".envrc", ".env.*", ".env-*", ".env~*", "*.env", ".npmrc", ".yarnrc", ".yarnrc.yml",
                    ".pypirc", ".netrc", "_netrc", ".git-credentials", ".pgpass", ".dockercfg", "id_rsa", "id_dsa",
                    "id_ecdsa", "id_ed25519", "*.pem", "*.key", ".c3")
CREDENTIAL_FOLDERS = (".ssh", ".aws", ".gnupg", ".docker", ".kube", ".config", ".c3")
DROPPED_FOLDERS = ("__pycache__", ".git", "node_modules", "target", ".venv", "improved")
DROPPED_SUFFIXES = (".pyc",)
SYMLINK = "a symbolic link, which is never followed"
DROPPED_FOLDER = "a folder that c3 leaves out"
COMPILED = "compiled Python, which c3 leaves out"
NOT_TEXT = "not a UTF-8 text file, and c3 uploads text only"


def _folder_reason(name: str) -> str | None:
    low = name.lower()
    if low in CREDENTIAL_FOLDERS:
        return "a credential folder, which c3 does not upload"
    if low in DROPPED_FOLDERS:
        return DROPPED_FOLDER
    return None


def _file_reason(name: str) -> str | None:
    low = name.lower()
    if any(fnmatchcase(low, pattern) for pattern in CREDENTIAL_FILES):
        return "a credential file, which c3 does not upload"
    if low.endswith(DROPPED_SUFFIXES):
        return COMPILED
    return None


def _is_text(data: bytes) -> bool:
    if b"\x00" in data:
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _file(p: Path) -> tuple[bytes | None, str | None]:
    """The bytes of a file that may be copied, or None and the reason it is left out."""
    mode = os.lstat(p).st_mode
    reason = (SYMLINK if stat.S_ISLNK(mode) else
              "not a regular file" if not stat.S_ISREG(mode) else _file_reason(p.name))
    if reason is not None:
        return None, reason
    data = p.read_bytes()
    return (data, None) if _is_text(data) else (None, NOT_TEXT)


def _walk(folder: Path, skip: Path | None) -> tuple[dict[str, bytes], list[tuple[Path, str]]]:
    """The text files below `folder` by path relative to it, and each file or folder left out with its reason."""
    kept: dict[str, bytes] = {}
    left: list[tuple[Path, str]] = []
    skip = skip.resolve() if skip is not None else None
    for here, dirs, names in os.walk(folder):
        here = Path(here)
        keep_dirs = []
        for d in sorted(dirs):
            p = here / d
            reason = (SYMLINK if p.is_symlink() else
                      "the output folder itself" if skip is not None and p.resolve() == skip else _folder_reason(d))
            if reason is None:
                keep_dirs.append(d)
            else:
                left.append((p, reason))
        dirs[:] = keep_dirs
        for name in sorted(names):
            data, reason = _file(here / name)
            if reason is None:
                kept[(here / name).relative_to(folder).as_posix()] = data
            else:
                left.append((here / name, reason))
    return kept, left


def collect(folder: Path, root: Path, skip: Path | None = None) -> tuple[dict[str, bytes], list[str]]:
    """The text files below `folder` by path relative to it, and the files left out as "`path`: reason", with the
    path relative to `root`. `skip` is a folder that is never copied (the output folder)."""
    kept, left = _walk(folder, skip)
    return kept, [f"`{Path(os.path.relpath(p, root)).as_posix()}`: {reason}" for p, reason in left]


def left_out(path: Path, root: Path) -> list[tuple[str, str]]:
    """Every file or folder at or below `path` (a file or a folder) that the writer would leave out, as (path relative
    to `root`, reason). A path that does not exist gives nothing."""
    path = Path(path)
    if path.is_symlink():
        found = [(path, SYMLINK)]
    elif path.is_dir():
        reason = _folder_reason(path.name)
        found = [(path, reason)] if reason is not None else _walk(path, None)[1]
    elif path.exists():
        reason = _file(path)[1]
        found = [] if reason is None else [(path, reason)]
    else:
        found = []
    return [(Path(os.path.relpath(p, root)).as_posix(), reason) for p, reason in found]


def copies_any(path: Path) -> bool:
    """True when the writer would copy at least one file at or below `path` (a file or a folder)."""
    path = Path(path)
    if path.is_symlink() or not path.exists():
        return False
    if path.is_dir():
        return _folder_reason(path.name) is None and bool(_walk(path, None)[0])
    return _file(path)[1] is None
