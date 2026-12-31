"""Project-relative file selection shared by wheels and source archives."""

from pathlib import Path

_IGNORED = {".git", ".venv", ".zig-cache", ".pytest_cache", ".ruff_cache", "__pycache__", "zig-out"}
_GENERATED = {".so", ".pyd", ".pyc", ".pyo", ".whl"}


def _eligible(path):
    return not _IGNORED.intersection(path.parts) and path.suffix.lower() not in _GENERATED


def sources(directory):
    for file in directory.rglob("*"):
        if _eligible(file) and file.is_file() and not file.is_symlink():
            yield file


def _matches(patterns):
    for pattern in patterns:
        glob = Path(pattern)
        # A trailing ** in pathlib on Python 3.10 only visits directories.
        if glob.name == "**":
            glob /= "*"
        yield from Path().glob(str(glob))


def select(paths, patterns, kind):
    """Match globs against files on disk, keeping the generated artifact out of the set."""
    includes = patterns["include"] + patterns[f"{kind}-include"]
    if kind == "sdist":
        # uv normally builds the wheel from this archive.
        includes += patterns["wheel-include"]
    excludes = set(_matches(patterns["exclude"] + patterns[f"{kind}-exclude"]))
    selected = set(paths)
    for path in _matches(includes):
        if not _eligible(path) or path.parts[0] in ("dist", "build"):
            continue
        if path.is_file() and not path.name.endswith(".tar.gz"):
            selected.add(path)
    return sorted(
        path
        for path in selected
        if path not in excludes and not excludes.intersection(path.parents)
    )
