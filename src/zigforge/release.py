"""Render tag-only GitHub workflows and validate artifacts before invoking uv publish."""

import json
import re
import subprocess
import sys
from importlib.resources import files
from pathlib import Path

from packaging.utils import parse_sdist_filename, parse_wheel_filename

from .audit import inspect_wheel
from .project import Project


def workflow(project: Project, versions=None, *, release=False, pypi=False):
    abi = project.config.abi
    requires = project.metadata.requires_python
    versions = versions or project.config.matrix.get("python")
    if not versions:
        versions = [
            f"3.{minor}"
            for minor in range(max(10, abi.minimum), 16)
            if not requires or requires.contains(f"3.{minor}")
        ]
        if abi.name == "abi3t":
            versions = [version + "t" for version in versions]
        elif abi.name == "abi3.abi3t":
            versions += [version + "t" for version in versions]
    if not versions:
        raise ValueError("No CI interpreters match requires-python. Specify --python.")
    versions = list(dict.fromkeys(versions))
    for value in versions:
        if not re.fullmatch(r"3\.[1-9]\d+t?", value):
            raise ValueError(f"Expected a CI Python version such as 3.13 or 3.15t: {value!r}")
        minor = int(value[2:].rstrip("t"))
        threaded = value.endswith("t")
        if (
            minor < 10
            or (requires and not requires.contains(value.rstrip("t")))
            or not abi.supports(minor, threaded)
            or (threaded and minor < 13)
            or (abi.name == "abi3t" and not threaded)
        ):
            raise ValueError(
                f"Python {value} is incompatible with {abi.name} and requires-python {requires or '>=3.10'}"
            )
    zig = project.config.zig_version or "0.17.1"
    if not re.fullmatch(r"\d+\.\d+\.\d+[-+.a-zA-Z0-9]*", zig):
        raise ValueError("Invalid Zig version for CI")
    # Build a stable wheel once per OS and exercise it on all requested interpreters.
    builds = [versions[0]] if abi.minimum else versions
    tests = " ".join(versions) if abi.minimum else '"$PYTHON_VERSION"'
    directory = files("zigforge") / "workflows"
    text = (directory / "build.yml").read_text(encoding="utf-8")
    for key, value in {
        "PYTHONS": json.dumps(builds),
        "ZIG": zig,
        "TESTS": tests,
        "FIRST": builds[0],
        "MODULE": ".".join(project.module.parts),
    }.items():
        text = text.replace(f"__{key}__", value)
    for feature, enabled in (("release", release), ("pypi", pypi)):
        if enabled:
            text += (directory / f"{feature}.yml").read_text(encoding="utf-8")
    return text


def generate(args):
    data = workflow(Project(), args.python, release=args.release, pypi=args.pypi)
    if args.output == "-":
        if not args.json:
            print(data, end="")
        return data
    path = Path(args.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink() or (path.exists() and not args.force):
        raise FileExistsError(f"Refusing to overwrite {path}")
    with path.open("w" if args.force else "x", encoding="utf-8", newline="\n") as stream:
        stream.write(data)
    print(path)
    return path


def publish(args):
    project = Project()
    paths = []
    for path in sorted(args.dist_dir.iterdir()):
        if path.is_symlink() or not path.is_file():
            continue
        if path.name.endswith(".whl"):
            name, version, *_ = parse_wheel_filename(path.name)
        elif path.name.endswith(".tar.gz"):
            name, version = parse_sdist_filename(path.name)
        else:
            continue
        if (name, version) != (project.metadata.canonical_name, project.metadata.version):
            continue
        if path.suffix == ".whl":
            inspect_wheel(path)
        paths.append(str(path.resolve()))
    if not paths:
        raise ValueError(f"No distributions found for {project.stem}")
    command = ["uv", "publish", "--trusted-publishing", args.trusted_publishing]
    if args.index:
        command.extend(["--index", args.index])
    if args.dry_run:
        command.append("--dry-run")
    subprocess.run([*command, *paths], check=True, stdout=sys.stderr)
    return paths
