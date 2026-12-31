"""PEP 517 and PEP 660 hooks for mixed Python and Zig projects."""

import gzip
import os
import shutil
import subprocess
import sys
import tarfile
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from wheel.wheelfile import WheelFile

from ._version import __version__ as __version__
from .project import Project, sources


def _compile(project, target, settings, prefix):
    zig = shutil.which(os.environ.get("ZIG", "zig"))
    if not zig:
        raise RuntimeError("Zig not found. Install Zig on PATH or set ZIG to its executable.")
    cache = project.option(settings, "headers", str(Path.home() / ".cache/zigforge"))
    command = [
        zig,
        "build",
        "extension",
        "--prefix",
        str(prefix),
        f"-Dpython={sys.executable}",
        f"-Dextension-suffix={target.suffix}",
        "-Doptimize=" + project.option(settings, "optimize", "ReleaseFast"),
        "-Dcpu=" + project.option(settings, "cpu", "baseline"),
    ]
    if target.zig != "native":
        command.append(f"-Dtarget={target.zig}")
    command.extend(target.headers(Path(cache).expanduser().resolve()))
    subprocess.run(command, check=True)
    binary = prefix / (project.module.name + target.suffix)
    if not binary.is_file():
        raise RuntimeError(f"Zig did not produce the expected extension: {binary}")
    return binary


def _metadata(metadata_directory, config_settings, editable):
    project = Project()
    target = project.target(config_settings, editable=editable)
    root = Path(metadata_directory) / project.info
    for name, data in project.dist_info(target.tag):
        file = root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)
    return project.info


def prepare_metadata_for_build_wheel(metadata_directory, config_settings=None):
    return _metadata(metadata_directory, config_settings, False)


def prepare_metadata_for_build_editable(metadata_directory, config_settings=None):
    return _metadata(metadata_directory, config_settings, True)


def _wheel(wheel_directory, config_settings, metadata_directory, editable):
    project = Project()
    target = project.target(config_settings, editable=editable)
    if metadata_directory is not None:
        root = Path(metadata_directory)
        if not (root / "METADATA").is_file() or not (root / "WHEEL").is_file():
            raise ValueError("Expected the prepared .dist-info directory")
        if f"Tag: {target.tag}" not in (root / "WHEEL").read_text(encoding="utf-8").splitlines():
            raise ValueError("Prepared metadata does not match the wheel target")
    filename = f"{project.stem}-{target.tag}.whl"
    output = Path(wheel_directory)
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.resolve()) as tmp:
        stage = Path(tmp)
        binary = _compile(project, target, config_settings, stage)
        destination = project.module.parent / binary.name
        with WheelFile(stage / filename, "w") as wheel:
            if editable:
                wheel.writestr(project.name + ".pth", str(project.source.resolve()) + "\n")
            else:
                for path in sources(project.package):
                    wheel.write(str(path), path.relative_to(project.source).as_posix())
                wheel.write(str(binary), destination.as_posix())
            if metadata_directory is not None:
                for path in sorted(root.rglob("*")):
                    if not path.is_file() or path.is_symlink():
                        continue
                    name = path.relative_to(root).as_posix()
                    if name != "RECORD":
                        wheel.write(str(path), project.info + "/" + name)
            else:
                for name, data in project.dist_info(target.tag):
                    wheel.writestr(project.info + "/" + name, data)
        if editable:
            # Only the compiled extension lives beside the editable sources.
            # Replace atomically so existing processes can keep their mapped library.
            installed = project.source / destination
            with TemporaryDirectory(dir=installed.parent) as staging:
                staged = shutil.copy2(binary, staging)
                os.replace(staged, installed)
        os.replace(stage / filename, output / filename)
    return filename


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    return _wheel(wheel_directory, config_settings, metadata_directory, False)


def build_editable(wheel_directory, config_settings=None, metadata_directory=None):
    return _wheel(wheel_directory, config_settings, metadata_directory, True)


def build_sdist(sdist_directory, config_settings=None):
    project = Project()
    filename = project.stem + ".tar.gz"
    output = Path(sdist_directory)
    output.mkdir(parents=True, exist_ok=True)
    epoch = int(os.environ.get("SOURCE_DATE_EPOCH", "0"))
    destination = output / filename
    files = list(project.source_files(exclude=destination.absolute()))
    with TemporaryDirectory(dir=output.resolve()) as tmp:
        staged = Path(tmp) / filename
        _write_sdist(project, files, staged, epoch)
        os.replace(staged, destination)
    return filename


def _write_sdist(project, files, staged, epoch):
    with (
        gzip.GzipFile(str(staged), "wb", mtime=epoch) as stream,
        tarfile.open(fileobj=stream, mode="w", format=tarfile.PAX_FORMAT) as archive,
    ):
        for path in files:
            info = archive.gettarinfo(str(path), project.stem + "/" + path.as_posix())
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            info.mtime = epoch
            with path.open("rb") as source:
                archive.addfile(info, source)
        metadata = project.metadata.as_rfc822().as_bytes()
        info = tarfile.TarInfo(project.stem + "/PKG-INFO")
        info.size, info.mtime = len(metadata), epoch
        archive.addfile(info, BytesIO(metadata))
