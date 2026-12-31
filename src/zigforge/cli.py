"""Command line tools for Zig extension projects."""

import argparse
import json
import subprocess
import sys
from contextlib import nullcontext, redirect_stdout
from dataclasses import asdict
from io import StringIO
from pathlib import Path

from pyproject_metadata import ConfigurationError

from . import __version__, build_sdist, build_wheel
from .abi import ABI, ABIS
from .audit import check_native, inspect_wheel, repair_wheel
from .buildscript import write_build
from .config import AUDIT_MODES, BUILD_OPTIONS, OPTIMIZATIONS
from .development import develop, parse_interval, watch
from .maintenance import clean, doctor
from .matrix import build_matrix, plan
from .project import Project
from .release import generate, publish
from .scaffold import init


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise argparse.ArgumentError(None, message)


def _parser():
    parser = _Parser(prog="zigforge", description=__doc__)
    parser.add_argument("--version", action="version", version=f"zigforge {__version__}")
    parser.add_argument("--json", action="store_true", help="emit machine-readable results")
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

    ci = commands.add_parser("generate-ci", help="generate a GitHub Actions workflow")
    ci.add_argument("provider", nargs="?", choices=["github"], default="github")
    ci.add_argument("-p", "--python", nargs="+", action="extend")
    ci.add_argument(
        "-o", "--output", default=".github/workflows/zigforge.yml", help="use - for stdout"
    )
    ci.add_argument("--stdout", dest="output", action="store_const", const="-")
    ci.add_argument("--release", action="store_true", help="create GitHub Releases on tag pushes")
    ci.add_argument(
        "--pypi", action="store_true", help="enable PyPI Trusted Publishing on tag pushes"
    )
    ci.add_argument("--force", action="store_true", help="replace an existing workflow")

    upload = commands.add_parser("publish", help="publish project distributions with uv")
    upload.add_argument("--dist-dir", type=Path, default=Path("dist"))
    upload.add_argument("--index", help="uv index name")
    upload.add_argument(
        "--trusted-publishing", choices=("automatic", "always", "never"), default="automatic"
    )
    upload.add_argument("--dry-run", action="store_true", help="validate without uploading")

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

    dev = commands.add_parser("develop", help="rebuild and install with uv sync")
    monitor = commands.add_parser("watch", help="repeat editable builds when project files change")
    test = commands.add_parser("test", help="build and run project tests with uv")
    test.add_argument("arguments", nargs=argparse.REMAINDER, help="custom command after --")
    for command in (dev, monitor, test):
        command.add_argument("-p", "--python", help="Python version or executable for uv")
    for command in (new, dev, monitor, test, build):
        command.add_argument("--abi", choices=ABIS)
        command.add_argument(
            "--minimum-python", dest="minimum-python", metavar="3.X", help="stable ABI floor"
        )
    for command in (dev, monitor, test, build):
        if command != monitor:
            command.add_argument("--watch", action="store_true", help="repeat on source changes")
        command.add_argument(
            "--interval", type=parse_interval, default=0.5, help="watch poll interval in seconds"
        )
        command.add_argument(
            "--incremental",
            action=argparse.BooleanOptionalAction,
            help="reuse unchanged native binaries",
        )
        command.add_argument(
            "--strip", action=argparse.BooleanOptionalAction, help="strip symbols at link time"
        )
        command.add_argument("--cpu", help="Zig CPU model and features")
        command.add_argument("--optimize", choices=OPTIMIZATIONS)
    for name, command in commands.choices.items():
        if name != "python":
            command.add_argument(
                "--json",
                action="store_true",
                default=argparse.SUPPRESS,
                help="emit machine-readable results",
            )
    return parser


def _build(args, settings, report):
    artifacts = []
    report.update(artifacts=artifacts, dry_run=args.dry_run)

    def artifact(name):
        path = args.out_dir / name
        artifacts.append(path)
        print(path)

    targets = args.target
    batch = (
        args.matrix
        or args.python is not None
        or args.find_interpreters
        or args.jobs is not None
        or (targets is not None and (len(targets) > 1 or targets == ["all"]))
    )
    if args.sdist and not args.wheel and (batch or settings or targets):
        raise ValueError("wheel options require --wheel when building an sdist")
    if args.jobs is not None and args.jobs < 1:
        raise ValueError("--jobs must be a positive integer")
    if args.sdist:
        if args.dry_run:
            artifact(Project().stem + ".tar.gz")
        else:
            artifact(build_sdist(args.out_dir))
        if not args.wheel:
            return

    if not batch and not args.dry_run:
        if targets:
            settings["target"] = targets[0]
        artifact(build_wheel(args.out_dir, settings))
        return

    project = Project()
    matrix = project.config.matrix if args.matrix else {}
    if args.matrix and not matrix:
        raise ValueError("Missing or empty [tool.zigforge.matrix]")
    policy = project.config.policy(settings)
    jobs = plan(
        project,
        policy=policy,
        requests=args.python or matrix.get("python"),
        targets=targets or matrix.get("targets"),
        find=args.find_interpreters,
        dry_run=args.dry_run,
    )
    report.update(
        abi=policy.name, jobs=[{"python": job.python.label, "target": job.target} for job in jobs]
    )
    artifacts.extend(
        build_matrix(
            jobs, settings, args.out_dir, args.jobs or matrix.get("jobs", 1), dry_run=args.dry_run
        )
    )


def _execute(args, report):
    if args.command == "inspect":
        reports = []
        for path in args.wheels:
            inspection = inspect_wheel(path)
            if args.audit == "check":
                check_native(path, inspection)
            reports.append(asdict(inspection))
            if not args.json:
                print(f"{path.name} OK  {inspection.files} files  {inspection.size} bytes")
                for binary in inspection.binaries:
                    print(f"  {binary}")
        if args.json:
            report["wheels"] = reports
        return 0
    if args.command == "repair":
        for path in args.wheels:
            fixed = repair_wheel(path, args.out_dir)
            report.setdefault("artifacts", []).append(fixed)
            print(fixed)
        return 0
    if args.command == "python":
        command = ["uv", "python", args.action, *args.arguments]
        if args.json:
            report["output"] = subprocess.check_output(command, text=True).strip()
            return 0
        return subprocess.run(command, check=False).returncode
    if args.command == "init":
        abi = ABI.parse(args.abi or "native", vars(args)["minimum-python"])
        init(args.directory, args.name, build_zig=args.build_zig, abi=abi)
        report.update(directory=args.directory.resolve(), abi=abi.name)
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
        report.update(
            project=project.stem, abi=project.config.abi.name, tag=project.options().target.tag
        )
        print(f"{project.stem} OK")
        return 0
    if args.command == "doctor":
        return doctor(report)
    if args.command == "clean":
        report["paths"] = clean(Project(), args.out_dir, dry_run=args.dry_run, cache=args.cache)
        return 0

    if args.command == "generate-ci":
        report["output"] = generate(args)
        return 0
    if args.command == "publish":
        report.update(dry_run=args.dry_run, artifacts=publish(args))
        return 0
    settings = {
        key: str(value).lower() if isinstance(value, bool) else value
        for key, value in vars(args).items()
        if key in BUILD_OPTIONS and key != "target" and value is not None
    }
    if args.command in ("develop", "test", "watch"):
        develop(args, settings, report)
    else:
        _build(args, settings, report)
    return 0


def _run(args):
    report = {"schema_version": 1, "command": args.command}
    machine = getattr(args, "json", False)
    try:
        with redirect_stdout(StringIO()) if machine else nullcontext():
            code = _execute(args, report)
    except (
        OSError,
        ValueError,
        TypeError,
        RuntimeError,
        ConfigurationError,
        subprocess.CalledProcessError,
    ) as exc:
        report.update(error=str(exc), kind=type(exc).__name__)
        if isinstance(exc, subprocess.CalledProcessError):
            report["exit_code"] = exc.returncode
        if not machine:
            print(f"zigforge: {exc}", file=sys.stderr)
        code = 1
    if machine:
        report["ok"] = code == 0
        result = report["wheels"] if args.command == "inspect" and not code else report
        print(json.dumps(result, default=str), flush=True)
    return code


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = _parser()
    try:
        args = parser.parse_args(argv)
    except argparse.ArgumentError as exc:
        options = argv[: argv.index("--")] if "--" in argv else argv
        if "--json" in options:
            print(
                json.dumps(
                    {"schema_version": 1, "ok": False, "kind": "ArgumentError", "error": str(exc)}
                )
            )
        else:
            parser.print_usage(sys.stderr)
            print(f"zigforge: {exc}", file=sys.stderr)
        return 2
    if args.command == "watch" or getattr(args, "watch", False):
        if args.incremental is None and not (
            args.command == "build" and args.sdist and not args.wheel
        ):
            args.incremental = True
        return watch(args.interval, lambda: _run(args))
    return _run(args)
