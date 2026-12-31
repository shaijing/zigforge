"""Command line tools for Zig extension projects."""

import argparse
import subprocess
import sys
from pathlib import Path

from pyproject_metadata import ConfigurationError

from . import __version__, build_sdist, build_wheel
from .project import BUILD_OPTIONS, OPTIMIZATIONS, Project
from .scaffold import init


def _parser():
    parser = argparse.ArgumentParser(prog="zigforge", description=__doc__)
    parser.add_argument("--version", action="version", version=f"zigforge {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    new = commands.add_parser("init", help="create a project in an empty directory")
    new.add_argument("directory", nargs="?", type=Path, default=Path("."))
    new.add_argument("--name", help="distribution name (defaults to the directory name)")

    build = commands.add_parser("build", help="build a wheel for the running CPython")
    build.add_argument("-o", "--out-dir", type=Path, default=Path("dist"))
    build.add_argument("--wheel", action="store_true", help="build a wheel (default)")
    build.add_argument("--sdist", action="store_true", help="build a source archive")
    build.add_argument("--target", help="Zig target, e.g. aarch64-linux-gnu.2.28")
    build.add_argument("--headers", help="cross-compilation header cache")

    develop = commands.add_parser("develop", help="rebuild and install with uv sync")
    develop.add_argument("-p", "--python", help="Python version or executable for uv")
    for command in (develop, build):
        command.add_argument("--cpu", help="Zig CPU model and features")
        command.add_argument("--optimize", choices=OPTIMIZATIONS)
    return parser


def main(argv=None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            init(args.directory, args.name)
            print(f"Created {args.directory.resolve()}")
            return 0

        settings = {
            key: value
            for key, value in vars(args).items()
            if key in BUILD_OPTIONS and value is not None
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
            if args.sdist and not args.wheel and settings:
                parser.error("wheel options require --wheel when building an sdist")
            if args.sdist:
                print(args.out_dir / build_sdist(args.out_dir))
            if args.wheel or not args.sdist:
                print(args.out_dir / build_wheel(args.out_dir, settings))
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
