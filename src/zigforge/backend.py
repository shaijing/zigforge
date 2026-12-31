"""Prepare metadata and build normal and editable wheels."""

import os
import shutil
import sysconfig
from importlib.machinery import EXTENSION_SUFFIXES
from pathlib import Path
from tempfile import TemporaryDirectory

from packaging.tags import parse_tag
from wheel.wheelfile import WheelFile

from .audit import check_native, inspect_wheel, repair_wheel
from .compiler import compile_extension
from .project import Project


def _check_editable(project, target):
    if target.abi.name == "abi3t" and not sysconfig.get_config_var("Py_GIL_DISABLED"):
        raise ValueError("abi3t editable installs need free-threaded CPython. Use -p 3.15t.")
    if not target.abi.minimum:
        return
    # A previously installed native extension can take precedence over a stable one.
    for suffix in EXTENSION_SUFFIXES:
        if suffix == target.suffix:
            break
        other = project.source / (str(project.module) + suffix)
        if other.is_file():
            raise ValueError(
                f"{other} would shadow the editable extension. Run zigforge clean first."
            )


def _metadata(metadata_directory, config_settings, editable):
    project = Project()
    options = project.options(config_settings, editable=editable)
    target = options.target
    if editable:
        _check_editable(project, target)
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
    options = project.options(config_settings, editable=editable)
    target = options.target
    if editable:
        _check_editable(project, target)
    if metadata_directory is not None:
        root = Path(metadata_directory)
        if not (root / "METADATA").is_file() or not (root / "WHEEL").is_file():
            raise ValueError("Expected the prepared .dist-info directory")
        lines = (root / "WHEEL").read_text(encoding="utf-8").splitlines()
        if {line[5:] for line in lines if line.startswith("Tag: ")} != set(
            map(str, parse_tag(target.tag))
        ):
            raise ValueError("Prepared metadata does not match the wheel target")
    files = [] if editable else list(project.wheel_files())
    filename = f"{project.stem}-{target.tag}.whl"
    output = Path(wheel_directory)
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.resolve()) as tmp:
        stage = Path(tmp)
        binary = compile_extension(project, options, stage)
        destination = project.module.parent / binary.name
        with WheelFile(stage / filename, "w") as wheel:
            if editable:
                wheel.writestr(project.name + ".pth", str(project.source.resolve()) + "\n")
            else:
                for path, name in files:
                    wheel.write(str(path), name)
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
        artifact = stage / filename
        if options.audit == "check":
            check_native(artifact, inspect_wheel(artifact))
        elif options.audit == "repair":
            artifact = repair_wheel(artifact, stage / "repaired", preserve_tags=True)
        os.replace(artifact, output / filename)
    return filename


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    return _wheel(wheel_directory, config_settings, metadata_directory, False)


def build_editable(wheel_directory, config_settings=None, metadata_directory=None):
    return _wheel(wheel_directory, config_settings, metadata_directory, True)
