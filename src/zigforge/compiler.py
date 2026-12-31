"""Invoke Zig without shell expansion."""

import mmap
import os
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

from .buildscript import write_build
from .config import Options
from .incremental import cached_build
from .project import Project
from .targets import resolve
from .universal import combine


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


def _normalize_musl(binary: Path, arch: str) -> None:
    # Zig can record libc.so, whereas the musllinux policy names musl by architecture.
    # Never modify a file that might be hard-linked to the Zig build cache.
    with (
        binary.open("rb") as stream,
        mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data,
    ):
        if data.find(b"libc.so\x00") == -1:
            return
    tool = shutil.which("patchelf")
    command = [tool] if tool else ["uvx", "patchelf"]
    patched = binary.with_suffix(".patched")
    subprocess.run(
        [
            *command,
            "--replace-needed",
            "libc.so",
            f"libc.musl-{arch}.so.1",
            "--output",
            str(patched),
            str(binary),
        ],
        check=True,
    )
    os.replace(patched, binary)


def compile_extension(project: Project, options: Options, prefix: Path) -> Path:
    zig = find_zig()
    if options.incremental:
        version = zig_version(zig, project.config.zig_version)
        return cached_build(
            project, options, zig, version, prefix, lambda: _build(zig, project, options, prefix)
        )
    if project.config.zig_version:
        zig_version(zig, project.config.zig_version)
    return _build(zig, project, options, prefix)


def _build(zig, project, options, prefix):
    if not options.target.slices:
        return _compile(zig, project, options, prefix)

    # Each slice needs its own headers, build script, install prefix and binary.
    binaries = []
    for request in options.target.slices:
        target = resolve(request, policy=options.target.abi)
        directory = prefix / request
        directory.mkdir()
        binaries.append(_compile(zig, project, replace(options, target=target), directory))
    output = prefix / (project.module.name + options.target.suffix)
    combine(binaries[0], binaries[1], output)
    return output


def _compile(zig: str, project: Project, options: Options, prefix: Path) -> Path:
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
    if target.abi.minimum:
        command.append(f"-Dlimited-api={target.abi.macro}")
        if target.abi.threaded:
            command.append("-Dabi3t=true")
    if options.strip is not None:
        command.append(f"-Dstrip={str(options.strip).lower()}")
    if target.zig != "native":
        command.append(f"-Dtarget={target.zig}")
    command.extend(target.headers(options.headers))
    for key, value in options.zig_options.items():
        if isinstance(value, bool):
            value = str(value).lower()
        command.append(f"-D{key}={value}")
    subprocess.run(command, check=True, stdout=sys.stderr)
    binary = prefix / (project.module.name + target.suffix)
    if not binary.is_file():
        raise RuntimeError(f"Zig did not produce the expected extension: {binary}")
    if target.zig.endswith("-linux-musl"):
        _normalize_musl(binary, target.zig.split("-")[0])
    return binary
