"""Invoke Zig without shell expansion."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

from .buildscript import write_build
from .config import Options
from .project import Project


def find_zig():
    zig = shutil.which(os.environ.get("ZIG", "zig"))
    if not zig:
        raise RuntimeError("Zig not found. Install Zig on PATH or set ZIG to its executable.")
    return zig


def zig_version(zig, expected=None):
    version = subprocess.check_output([zig, "version"], text=True).strip()
    if expected and version != expected:
        raise ValueError(f"Expected Zig {expected}, found {version} at {zig}")
    return version


def compile_extension(project: Project, options: Options, prefix: Path) -> Path:
    zig = find_zig()
    if project.config.zig_version:
        zig_version(zig, project.config.zig_version)
    target = options.target
    command = [zig, "build", project.config.build_step]
    if project.build_file is None:
        directory = prefix / "zigforge-build"
        directory.mkdir()
        write_build(
            directory,
            name=project.module.name,
            source=project.entry_point().resolve(),
            step=project.config.build_step,
        )
        command.extend(["--build-file", str(directory / "build.zig")])
        if "ZIG_LOCAL_CACHE_DIR" not in os.environ:
            command.extend(["--cache-dir", str(project.root / ".zig-cache")])
    elif not project.build_file.is_file():
        raise FileNotFoundError(f"Missing build-file: {project.build_file}")
    elif project.build_file != Path("build.zig"):
        command.extend(["--build-file", str(project.build_file)])
    command.extend(
        [
            "--prefix",
            str(prefix),
            f"-Dpython={sys.executable}",
            f"-Dextension-suffix={target.suffix}",
            f"-Doptimize={options.optimize}",
            f"-Dcpu={options.cpu}",
        ]
    )
    if options.strip is not None:
        command.append(f"-Dstrip={str(options.strip).lower()}")
    if target.zig != "native":
        command.append(f"-Dtarget={target.zig}")
    command.extend(target.headers(options.headers))
    for key, value in options.zig_options.items():
        if isinstance(value, bool):
            value = str(value).lower()
        command.append(f"-D{key}={value}")
    subprocess.run(command, check=True)
    binary = prefix / (project.module.name + target.suffix)
    if not binary.is_file():
        raise RuntimeError(f"Zig did not produce the expected extension: {binary}")
    return binary
