"""Read ZigForge project settings and assemble Python distribution metadata."""

import sys
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

from pyproject_metadata import StandardMetadata

from ._version import __version__
from .targets import resolve

OPTIMIZATIONS = ("Debug", "ReleaseFast", "ReleaseSafe", "ReleaseSmall")
BUILD_OPTIONS = ("target", "headers", "cpu", "optimize")


def _relative(path):
    path = Path(path)
    if path.anchor or ".." in path.parts:
        raise ValueError(f"Expected a project-relative path, got {path}")
    return path


def sources(directory):
    for file in sorted(directory.rglob("*")):
        if "__pycache__" in file.parts or file.suffix in {".pyd", ".so", ".pyc", ".pyo"}:
            continue
        if file.is_file() and not file.is_symlink():
            yield file


class Project:
    def __init__(self):
        with open("pyproject.toml", "rb") as stream:
            data = tomllib.load(stream)
        self.metadata = StandardMetadata.from_pyproject(data)
        if self.metadata.dynamic or self.metadata.version is None:
            raise ValueError("zigforge requires static [project] metadata")
        self.name = self.metadata.canonical_name.replace("-", "_")
        self.stem = f"{self.name}-{self.metadata.version}"
        self.info = self.stem + ".dist-info"
        self.root = Path.cwd().resolve()
        tools = data.get("tool", {})
        self.config = tools.get("zigforge") if isinstance(tools, dict) else None
        if self.config is None:
            raise ValueError("Missing [tool.zigforge] table in pyproject.toml")
        if not isinstance(self.config, dict):
            raise TypeError("[tool.zigforge] must be a table")
        unknown = self.config.keys() - {
            *BUILD_OPTIONS,
            "module-name",
            "python-source",
            "sdist-include",
        }
        if unknown:
            raise ValueError(f"Unknown [tool.zigforge] option: {min(unknown)}")
        for key in (*BUILD_OPTIONS, "python-source", "module-name"):
            if key in self.config and not isinstance(self.config[key], str):
                raise ValueError(f"{key} must be a string")
        includes = self.config.get("sdist-include", [])
        if not isinstance(includes, list) or not all(isinstance(p, str) and p for p in includes):
            raise ValueError("sdist-include must be a list of file patterns")
        self.backend_paths = data.get("build-system", {}).get("backend-path", [])
        if not isinstance(self.backend_paths, list) or not all(
            isinstance(p, str) for p in self.backend_paths
        ):
            raise ValueError("backend-path must be a list of directories")
        parts = self.config.get("module-name", "").split(".")
        if len(parts) < 2 or not all(part.isidentifier() for part in parts):
            raise ValueError("module-name must be a dotted name such as 'package._native'")
        self.module = Path(*parts)
        self.source = _relative(self.config.get("python-source", "python"))
        self.package = self.source / parts[0]
        parent = self._check_path(self.source / self.module.parent)
        if not parent.is_dir():
            raise FileNotFoundError(f"Missing Python package directory: {parent}")

    def _check_path(self, path):
        # Compare canonical paths on both sides, including Windows short names.
        if path.is_symlink() or not path.resolve().is_relative_to(self.root):
            raise ValueError(f"Invalid source file: {path}")
        return path

    def target(self, settings, *, editable=False):
        target = resolve(self.option(settings, "target", "native"))
        if editable and target.distribution:
            raise ValueError("Editable installs require a native target")
        return target

    def option(self, settings, key, default):
        value = (settings or {}).get(key, self.config.get(key, default))
        if isinstance(value, list) and len(value) == 1:
            value = value[0]
        if not isinstance(value, str) or not value:
            raise ValueError(f"Expected one value for {key}")
        if key == "optimize" and value not in OPTIMIZATIONS:
            raise ValueError(
                f"Invalid optimize value {value!r}. Expected one of {', '.join(OPTIMIZATIONS)}"
            )
        return value

    def licenses(self):
        files = list(self.metadata.license_files or [])
        if legacy := getattr(self.metadata.license, "file", None):
            files.append(legacy)
        return [self._check_path(_relative(path)) for path in files]

    def dist_info(self, tag):
        yield "METADATA", self.metadata.as_rfc822().as_bytes()
        yield (
            "WHEEL",
            (
                f"Wheel-Version: 1.0\nGenerator: zigforge {__version__}\n"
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

    def source_files(self, *, exclude=None):
        paths = {Path("pyproject.toml"), Path("build.zig"), *self.licenses()}
        if self.metadata.readme and self.metadata.readme.file:
            paths.add(_relative(self.metadata.readme.file))
        if Path("build.zig.zon").is_file():
            paths.add(Path("build.zig.zon"))
        paths.update(sources(self.package))
        paths.update(sources(Path("src")))
        for path in self.backend_paths:
            paths.update(sources(_relative(path) / "zigforge"))
        for pattern in self.config.get("sdist-include", []):
            for file in Path().glob(str(_relative(pattern))):
                if file.is_file():
                    paths.add(file)
        paths.discard(Path("PKG-INFO"))
        for path in sorted(paths):
            if path.absolute() != exclude:
                yield self._check_path(path)
