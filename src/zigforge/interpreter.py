"""Use uv for Python selection, downloads and discovery."""

import json
import platform
import subprocess
import sys
import sysconfig
from dataclasses import dataclass
from pathlib import Path

from packaging.version import Version


@dataclass(frozen=True)
class Interpreter:
    request: str
    version: Version
    threaded: bool

    @property
    def label(self):
        return f"{self.version.major}.{self.version.minor}" + ("t" if self.threaded else "")

    def compatible(self, requires_python):
        return self.version >= Version("3.10") and (
            not requires_python or self.version in requires_python
        )


def _has_headers(executable):
    # Prefer a full development installation over a runtime-only system Python.
    try:
        include = subprocess.check_output(
            [executable, "-I", "-c", 'import sysconfig; print(sysconfig.get_path("include"))'],
            text=True,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return False
    return bool(include) and (Path(include) / "Python.h").is_file()


def discover(requires_python):
    """Choose the newest compatible installed patch for each CPython ABI."""
    raw = subprocess.check_output(
        ["uv", "python", "list", "--only-installed", "--output-format", "json"],
        text=True,
        encoding="utf-8",
    )
    found = {}
    seen = set()
    for item in json.loads(raw):
        if item["implementation"] != "cpython" or not item.get("path"):
            continue
        if item["variant"] not in ("default", "freethreaded"):
            continue
        python = Interpreter(
            item["path"], Version(item["version"]), item["variant"] == "freethreaded"
        )
        if not python.compatible(requires_python):
            continue
        previous = found.get(python.label)
        path = Path(python.request).resolve()
        if (previous and previous.version >= python.version) or path in seen:
            continue
        seen.add(path)
        if _has_headers(python.request):
            found[python.label] = python
        else:
            print(
                f"Skipping {python.request} (missing Python.h or unusable interpreter)",
                file=sys.stderr,
            )
    if not found:
        raise ValueError(
            f"uv found no installed CPython with Python.h matching {requires_python or '>=3.10'}"
        )
    return sorted(found.values(), key=lambda item: (item.version, item.threaded))


_PROBE = """import json, platform, sys, sysconfig
print(json.dumps([sys.implementation.name, platform.python_version(),
                  bool(sysconfig.get_config_var("Py_GIL_DISABLED"))]))
"""


def select(request, requires_python, *, dry_run):
    if not request:
        raise ValueError("Empty Python request")
    if request == sys.executable:
        python = Interpreter(
            sys.executable,
            Version(platform.python_version()),
            bool(sysconfig.get_config_var("Py_GIL_DISABLED")),
        )
    else:
        # Let uv resolve the exact same request as uv build, including path and 't' forms.
        command = ["uv", "run", "--no-project", "--isolated", "--python", request]
        if dry_run:
            command.append("--no-python-downloads")
        raw = subprocess.check_output([*command, "python", "-I", "-c", _PROBE], text=True)
        implementation, version, threaded = json.loads(raw)
        if implementation != "cpython":
            raise ValueError(f"{request} resolved to {implementation}. ZigForge requires CPython.")
        python = Interpreter(request, Version(version), threaded)
    if not python.compatible(requires_python):
        raise ValueError(
            f"Unsupported CPython {python.version} for this project (requires {requires_python or '>=3.10'})"
        )
    return python
