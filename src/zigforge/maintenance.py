"""Local build diagnostics and project-scoped cleanup."""

import platform
import re
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

from packaging.utils import parse_sdist_filename, parse_wheel_filename
from pyproject_metadata import ConfigurationError

from ._version import __version__
from .compiler import find_zig, zig_version
from .project import Project


def doctor(report=None) -> int:
    checks = {}
    if report is not None:
        report.update(
            version=__version__,
            python=platform.python_version(),
            executable=sys.executable,
            platform=sysconfig.get_platform(),
            free_threaded=bool(sysconfig.get_config_var("Py_GIL_DISABLED")),
            checks=checks,
        )
    print(f"ZigForge {__version__}")
    print(f"Python {platform.python_version()} ({sys.executable})")
    errors = []

    def inspect(name, probe):
        try:
            value = str(probe())
            checks[name] = {"ok": True, "value": value}
            print(f"[ok] {name}  {value}")
        except (
            OSError,
            ValueError,
            TypeError,
            RuntimeError,
            ConfigurationError,
            subprocess.CalledProcessError,
        ) as exc:
            checks[name] = {"ok": False, "error": str(exc)}
            errors.append(name)
            print(f"[error] {name}  {exc}")

    project = None

    def check_project():
        nonlocal project
        project = Project()
        project.check()
        target = project.options().target
        if report is not None:
            report.update(
                project=project.stem, abi=target.abi.name, tag=target.tag, target=target.zig
            )
        script = project.build_file or f"generated from {project.config.root_source}"
        return f"{project.stem}  {target.zig}  {target.tag}  {script}"

    def check_zig():
        zig = find_zig()
        version = zig_version(zig, project.config.zig_version if project else None)
        return f"{version} ({zig})"

    def check_headers():
        path = Path(sysconfig.get_path("include")) / "Python.h"
        if not path.is_file():
            raise FileNotFoundError(path)
        return path

    inspect("project", check_project)
    inspect("Zig", check_zig)
    inspect("uv", lambda: subprocess.check_output(["uv", "--version"], text=True).strip())
    inspect("host headers", check_headers)
    return int(bool(errors))


def _artifacts(project, output):
    if output.is_dir():
        if output.is_symlink() or not output.resolve().is_relative_to(project.root):
            raise ValueError(f"Refusing to clean outside the project: {output}")
        for path in sorted(output.iterdir()):
            if not path.is_file() or path.is_symlink():
                continue
            try:
                if path.name.endswith(".whl"):
                    name = parse_wheel_filename(path.name)[0]
                elif path.name.endswith(".tar.gz"):
                    name = parse_sdist_filename(path.name)[0]
                else:
                    continue
            except ValueError:
                continue
            if name == project.metadata.canonical_name:
                yield path

    module = project.source / project.module
    for path in sorted(module.parent.glob(module.name + ".*")):
        suffix = path.name[len(module.name) :]
        if (
            path.is_file()
            and not path.is_symlink()
            and re.fullmatch(
                r"\.(?:abi3t?\.so|pyd|cpython-\d+[a-z]*-[\w-]+\.so|cp\d+[a-z]*-[\w-]+\.pyd)", suffix
            )
        ):
            yield path


def clean(project, output, *, dry_run, cache):
    paths = list(_artifacts(project, output))
    local = Path(".zig-cache")
    if cache and local.is_dir():
        if local.is_symlink() or not local.resolve().is_relative_to(project.root):
            raise ValueError(f"Refusing to clean linked cache: {local}")
        paths.append(local)
    for path in paths:
        print(f"{'Would remove' if dry_run else 'Removing'} {path}")
        if not dry_run:
            if path == local:
                shutil.rmtree(path)
            else:
                path.unlink()
    if not paths:
        print("No build artifacts found.")
    return paths
