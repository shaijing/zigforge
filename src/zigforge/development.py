"""Run editable builds and tests, optionally repeating on source changes."""

import math
import subprocess
import sys
import time
from pathlib import Path

from pyproject_metadata import ConfigurationError

from .project import Project
from .selection import sources


def develop(args, settings, report):
    project = Project()
    name = project.name
    command = ["uv", "sync", "--inexact", "--reinstall-package", name]
    if args.python:
        command.extend(["--python", args.python])
    for key, value in dict(settings, target="native").items():
        command.extend(["--config-settings-package", f"{name}:{key}={value}"])
    output = {"stdout": sys.stderr} if args.json else {}
    subprocess.run(command, check=True, **output)
    report["project"] = project.stem
    if args.command != "test":
        return
    test = args.arguments
    if test[:1] == ["--"]:
        test = test[1:]
    if not test:
        if any(Path("tests").rglob("test*.py")):
            test = ["python", "-m", "unittest", "discover", "-s", "tests"]
        else:
            module = ".".join(project.module.parts)
            test = ["python", "-I", "-c", f"import importlib; importlib.import_module({module!r})"]
    report["test"] = test
    subprocess.run(["uv", "run", "--no-sync", "--", *test], check=True, **output)


def snapshot():
    paths = {Path("pyproject.toml"), Path("build.zig"), Path("build.zig.zon"), Path("zigforge.zig")}
    paths.update(sources(Path("tests")))
    paths.update(sources(Path("src")))
    try:
        project = Project()
        paths.update(project.source_files())
        paths.update(sources(project.package))
    except (OSError, ValueError, TypeError, ConfigurationError):
        # A save can temporarily remove a file or leave incomplete TOML.
        pass
    state = {}
    for path in paths:
        try:
            stat = path.stat()
        except OSError:
            continue
        state[path] = stat.st_mtime_ns, stat.st_size
    return state


def parse_interval(value):
    interval = float(value)
    if not math.isfinite(interval) or interval <= 0:
        raise ValueError("--interval must be a positive number")
    return interval


def watch(interval, run):
    print("Watching sources and tests. Press Ctrl+C to stop.", file=sys.stderr)
    try:
        previous = snapshot()
        run()
        while True:
            time.sleep(interval)
            current = snapshot()
            if current == previous:
                continue
            # Wait for one quiet interval so atomic saves trigger just one build.
            while True:
                time.sleep(interval)
                latest = snapshot()
                if current == latest:
                    break
                current = latest
            previous = current
            run()
    except KeyboardInterrupt:
        return 0
