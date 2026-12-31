"""Command line tools for Zig extension projects."""

import argparse
import json
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

from pyproject_metadata import ConfigurationError

from . import __version__, build_sdist, build_wheel
from .audit import check_native, inspect_wheel, repair_wheel
from .buildscript import write_build
from .config import AUDIT_MODES, BUILD_OPTIONS, OPTIMIZATIONS
from .maintenance import clean, doctor
from .matrix import build_matrix, plan
from .project import Project
from .scaffold import init


def _parser():
    parser = argparse.ArgumentParser(prog="zigforge", description=__doc__)
    parser.add_argument("--version", action="version", version=f"zigforge {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("check", help="validate configuration and source files without building")
    commands.add_parser("doctor", help="diagnose the current project and local toolchain")
    cleanup = commands.add_parser(
        "clean", help="remove project wheels, sdists and editable extensions"
    )
    cleanup.add_argument("-o", "--out-dir", type=Path, default=Path("dist"))
    cleanup.add_argument("--dry-run", action="store_true", help="list files without removing them")
    cleanup.add_argument("--cache", action="store_true", help="also remove the local .zig-cache")

    python = commands.add_parser("python", help="delegate Python management to uv")
    python.add_argument("action", choices=("list", "find", "install"))
    python.add_argument("arguments", nargs=argparse.REMAINDER)

    inspect = commands.add_parser("inspect", help="verify wheel contents and RECORD")
    inspect.add_argument("wheels", nargs="+", type=Path)
    inspect.add_argument("--audit", choices=("skip", "check"), default="skip")
    inspect.add_argument("--json", action="store_true")
    repair = commands.add_parser("repair", help="bundle native dependencies and recheck wheels")
    repair.add_argument("wheels", nargs="+", type=Path)
    repair.add_argument("-o", "--out-dir", type=Path, default=Path("wheelhouse"))

    new = commands.add_parser("init", help="create a project in an empty directory")
    new.add_argument("directory", nargs="?", type=Path, default=Path("."))
    new.add_argument("--name", help="distribution name (defaults to the directory name)")

    new.add_argument(
        "--build-zig", action="store_true", help="include a customizable build.zig and helper"
    )
    generate = commands.add_parser(
        "generate-build", help="write build.zig and zigforge.zig without overwriting files"
    )
    generate.add_argument("--helper-only", action="store_true", help="only copy zigforge.zig")

    build = commands.add_parser("build", help="build wheels and source archives")
    build.add_argument("-o", "--out-dir", type=Path, default=Path("dist"))
    build.add_argument("--wheel", action="store_true", help="build a wheel (default)")
    build.add_argument("--sdist", action="store_true", help="build a source archive")
    selection = build.add_mutually_exclusive_group()
    selection.add_argument(
        "-p", "--python", nargs="+", action="extend", help="uv Python requests or paths"
    )
    selection.add_argument(
        "--find-interpreters", action="store_true", help="use installed compatible CPython versions"
    )
    build.add_argument(
        "--target", nargs="+", action="extend", help="Zig targets, universal2-macos, native or all"
    )
    build.add_argument("--matrix", action="store_true", help="load [tool.zigforge.matrix]")
    build.add_argument("-j", "--jobs", type=int, help="maximum concurrent wheel builds")
    build.add_argument("--dry-run", action="store_true", help="preview builds without compiling")
    build.add_argument(
        "--audit", choices=AUDIT_MODES, help="check or repair native wheel dependencies"
    )
    build.add_argument("--headers", help="cross-compilation header cache")

    develop = commands.add_parser("develop", help="rebuild and install with uv sync")
    develop.add_argument("-p", "--python", help="Python version or executable for uv")
    for command in (develop, build):
        command.add_argument(
            "--strip", action=argparse.BooleanOptionalAction, help="strip symbols at link time"
        )
        command.add_argument("--cpu", help="Zig CPU model and features")
        command.add_argument("--optimize", choices=OPTIMIZATIONS)
    return parser


def _build(args, settings, parser):
    targets = args.target
    batch = (
        args.matrix
        or args.python is not None
        or args.find_interpreters
        or args.jobs is not None
        or (targets is not None and (len(targets) > 1 or targets == ["all"]))
    )
    if args.sdist and not args.wheel and (batch or settings or targets):
        parser.error("wheel options require --wheel when building an sdist")
    if args.jobs is not None and args.jobs < 1:
        parser.error("--jobs must be a positive integer")
    if args.sdist:
        if args.dry_run:
            print(args.out_dir / (Project().stem + ".tar.gz"))
        else:
            print(args.out_dir / build_sdist(args.out_dir))
        if not args.wheel:
            return

    if not batch and not args.dry_run:
        if targets:
            settings["target"] = targets[0]
        print(args.out_dir / build_wheel(args.out_dir, settings))
        return

    project = Project()
    matrix = project.config.matrix if args.matrix else {}
    if args.matrix and not matrix:
        raise ValueError("Missing or empty [tool.zigforge.matrix]")
    jobs = plan(
        project,
        requests=args.python or matrix.get("python"),
        targets=targets or matrix.get("targets"),
        find=args.find_interpreters,
        dry_run=args.dry_run,
    )
    build_matrix(
        jobs, settings, args.out_dir, args.jobs or matrix.get("jobs", 1), dry_run=args.dry_run
    )


def main(argv=None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "inspect":
            reports = []
            for path in args.wheels:
                report = inspect_wheel(path)
                if args.audit == "check":
                    check_native(path, report)
                reports.append(asdict(report))
                if not args.json:
                    print(f"{path.name} OK  {report.files} files  {report.size} bytes")
                    for binary in report.binaries:
                        print(f"  {binary}")
            if args.json:
                print(json.dumps(reports, indent=2))
            return 0
        if args.command == "repair":
            for path in args.wheels:
                print(repair_wheel(path, args.out_dir))
            return 0
        if args.command == "python":
            return subprocess.run(
                ["uv", "python", args.action, *args.arguments], check=False
            ).returncode
        if args.command == "init":
            init(args.directory, args.name, build_zig=args.build_zig)
            print(f"Created {args.directory.resolve()}")
            return 0

        if args.command == "generate-build":
            if args.helper_only:
                write_build(Path.cwd(), helper_only=True)
                print("Created zigforge.zig")
            else:
                project = Project()
                if project.config.build_file != Path("build.zig"):
                    raise ValueError("generate-build requires the default build-file")
                write_build(
                    project.root,
                    name=project.module.name,
                    source=project.entry_point(),
                    step=project.config.build_step,
                )
                print("Created build.zig and zigforge.zig")
            return 0
        if args.command == "check":
            project = Project()
            project.check()
            print(f"{project.stem} OK")
            return 0
        if args.command == "doctor":
            return doctor()
        if args.command == "clean":
            clean(Project(), args.out_dir, dry_run=args.dry_run, cache=args.cache)
            return 0

        settings = {
            key: str(value).lower() if isinstance(value, bool) else value
            for key, value in vars(args).items()
            if key in BUILD_OPTIONS and key != "target" and value is not None
        }
        if args.command == "develop":
            name = Project().name
            command = ["uv", "sync", "--inexact", "--reinstall-package", name]
            if args.python:
                command.extend(["--python", args.python])
            for key, value in dict(settings, target="native").items():
                command.extend(["--config-settings-package", f"{name}:{key}={value}"])
            subprocess.run(command, check=True)
        else:
            _build(args, settings, parser)
    except (
        OSError,
        ValueError,
        TypeError,
        RuntimeError,
        ConfigurationError,
        subprocess.CalledProcessError,
    ) as exc:
        print(f"zigforge: {exc}", file=sys.stderr)
        return 1
    return 0
