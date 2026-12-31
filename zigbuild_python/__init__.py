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

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

from pyproject_metadata import StandardMetadata
from wheel.wheelfile import WheelFile

from .targets import resolve

__version__ = "0.1.0"


def _relative(path):
    path = Path(path)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError(f"Expected a project-relative path, got {path}")
    return path


def _sources(directory):
    for file in sorted(directory.rglob("*")):
        if "__pycache__" in file.parts or file.suffix in {".pyd", ".so", ".pyc", ".pyo"}:
            continue
        if file.is_file() and not file.is_symlink():
            yield file


class _Project:
    def __init__(self):
        with open("pyproject.toml", "rb") as stream:
            data = tomllib.load(stream)
        self.metadata = StandardMetadata.from_pyproject(data)
        if self.metadata.dynamic or self.metadata.version is None:
            raise ValueError("zigbuild-python requires static [project] metadata")
        self.name = self.metadata.canonical_name.replace("-", "_")
        self.stem = f"{self.name}-{self.metadata.version}"
        self.info = self.stem + ".dist-info"
        self.config = data["tool"]["zigbuild"]
        includes = self.config.get("sdist-include", [])
        if not isinstance(includes, list) or not all(isinstance(p, str) for p in includes):
            raise ValueError("sdist-include must be a list of file patterns")
        self.backend_paths = data["build-system"].get("backend-path", [])
        parts = self.config["module-name"].split(".")
        if len(parts) < 2 or not all(part.isidentifier() for part in parts):
            raise ValueError("module-name must be a dotted name such as 'package._native'")
        self.module = Path(*parts)
        self.source = _relative(self.config.get("python-source", "python"))
        self.package = self.source / parts[0]
        if not (self.source / self.module.parent).is_dir():
            raise FileNotFoundError(self.source / self.module.parent)

    def option(self, settings, key, default):
        value = (settings or {}).get(key, self.config.get(key, default))
        if isinstance(value, list) and len(value) == 1:
            value = value[0]
        if not isinstance(value, str) or not value:
            raise ValueError(f"Expected one value for {key}")
        return value

    def licenses(self):
        files = list(self.metadata.license_files or [])
        if legacy := getattr(self.metadata.license, "file", None):
            files.append(legacy)
        return [_relative(path) for path in files]

    def dist_info(self, tag):
        yield "METADATA", self.metadata.as_rfc822().as_bytes()
        yield (
            "WHEEL",
            (
                f"Wheel-Version: 1.0\nGenerator: zigbuild-python {__version__}\n"
                f"Root-Is-Purelib: false\nTag: {tag}\n"
            ).encode(),
        )
        groups = dict(self.metadata.entrypoints)
        groups["console_scripts"] = self.metadata.scripts
        groups["gui_scripts"] = self.metadata.gui_scripts
        entries = []
        for group, commands in groups.items():
            if commands:
                entries.append(f"[{group}]\n")
                entries.extend(f"{key} = {value}\n" for key, value in commands.items())
        if entries:
            yield "entry_points.txt", "".join(entries).encode()
        for path in self.licenses():
            yield "licenses/" + path.as_posix(), path.read_bytes()

    def source_files(self):
        paths = {Path("pyproject.toml"), Path("build.zig"), *self.licenses()}
        if self.metadata.readme and self.metadata.readme.file:
            paths.add(_relative(self.metadata.readme.file))
        if Path("build.zig.zon").is_file():
            paths.add(Path("build.zig.zon"))
        paths.update(_sources(self.package))
        paths.update(_sources(Path("src")))
        for path in self.backend_paths:
            paths.update(_sources(_relative(path) / "zigbuild_python"))
        for pattern in self.config.get("sdist-include", []):
            for file in Path().glob(str(_relative(pattern))):
                if file.is_file():
                    paths.add(file)
        # Windows may report the working directory using a short name or a
        # junction. Compare canonical paths on both sides of the boundary.
        root = Path.cwd().resolve()
        for path in sorted(paths):
            if path.is_symlink() or not path.resolve().is_relative_to(root):
                raise ValueError(f"Invalid source file: {path}")
            yield path


def _compile(project, target, settings, prefix):
    zig = shutil.which(os.environ.get("ZIG", "zig"))
    if not zig:
        raise RuntimeError("Zig not found. Install Zig on PATH or set ZIG to its executable.")
    cache = project.option(settings, "headers", str(Path.home() / ".cache/zigbuild-python"))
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


def prepare_metadata_for_build_wheel(metadata_directory, config_settings=None):
    project = _Project()
    target = resolve(project.option(config_settings, "target", "native"))
    root = Path(metadata_directory) / project.info
    for name, data in project.dist_info(target.tag):
        file = root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)
    return project.info


prepare_metadata_for_build_editable = prepare_metadata_for_build_wheel


def _wheel(wheel_directory, config_settings, metadata_directory, editable):
    project = _Project()
    target = resolve(project.option(config_settings, "target", "native"))
    if editable and target.distribution:
        raise ValueError("Editable installs require a native target")
    filename = f"{project.stem}-{target.tag}.whl"
    output = Path(wheel_directory)
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.resolve()) as tmp:
        stage = Path(tmp)
        binary = _compile(project, target, config_settings, stage)
        destination = project.module.parent / binary.name
        with WheelFile(stage / filename, "w") as wheel:
            if editable:
                # Only the compiled extension lives beside the editable sources.
                # Replace atomically so existing processes can keep their mapped library.
                installed = project.source / destination
                with TemporaryDirectory(dir=installed.parent) as staging:
                    staged = shutil.copy2(binary, staging)
                    os.replace(staged, installed)
                wheel.writestr(project.name + ".pth", str(project.source.resolve()) + "\n")
            else:
                for path in _sources(project.package):
                    wheel.write(str(path), path.relative_to(project.source).as_posix())
                wheel.write(str(binary), destination.as_posix())
            if metadata_directory is not None:
                root = Path(metadata_directory)
                if not (root / "METADATA").is_file() or not (root / "WHEEL").is_file():
                    raise ValueError("Expected the prepared .dist-info directory")
                for path in sorted(root.rglob("*")):
                    if not path.is_file() or path.is_symlink():
                        continue
                    name = path.relative_to(root).as_posix()
                    if name != "RECORD":
                        wheel.write(str(path), project.info + "/" + name)
            else:
                for name, data in project.dist_info(target.tag):
                    wheel.writestr(project.info + "/" + name, data)
        os.replace(stage / filename, output / filename)
    return filename


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    return _wheel(wheel_directory, config_settings, metadata_directory, False)


def build_editable(wheel_directory, config_settings=None, metadata_directory=None):
    return _wheel(wheel_directory, config_settings, metadata_directory, True)


def build_sdist(sdist_directory, config_settings=None):
    project = _Project()
    filename = project.stem + ".tar.gz"
    output = Path(sdist_directory)
    output.mkdir(parents=True, exist_ok=True)
    epoch = int(os.environ.get("SOURCE_DATE_EPOCH", "0"))
    with (
        gzip.GzipFile(str(output / filename), "wb", mtime=epoch) as stream,
        tarfile.open(fileobj=stream, mode="w", format=tarfile.PAX_FORMAT) as archive,
    ):
        for path in project.source_files():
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
    return filename
