"""Read ZigForge project settings and assemble Python distribution metadata."""

import sys
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

from packaging.tags import parse_tag
from pyproject_metadata import StandardMetadata

from ._version import __version__
from .config import Config, relative
from .selection import select, sources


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
        self.config = Config(data)
        self.build_file = self._check_path(self.config.build_file)
        if "build-file" not in self.config.base and not self.build_file.exists():
            self.build_file = None
        self.module = self.config.module
        self.source = self.config.source
        self.package = self.source / self.module.parts[0]
        parent = self._check_path(self.source / self.module.parent)
        if not parent.is_dir():
            raise FileNotFoundError(f"Missing Python package directory: {parent}")

    def _check_path(self, path):
        # Compare canonical paths on both sides, including Windows short names.
        if path.is_symlink() or not path.resolve().is_relative_to(self.root):
            raise ValueError(f"Invalid source file: {path}")
        return path

    def entry_point(self):
        source = self._check_path(self.config.root_source)
        if not source.is_file():
            raise FileNotFoundError(
                f"Missing Zig source {source}. Set root-source-file or provide build.zig."
            )
        return source

    def options(self, settings=None, *, editable=False):
        options = self.config.options(settings, editable=editable)
        if self.build_file is None and options.zig_options:
            raise ValueError("Custom zig-options require a build.zig that declares them")
        return options

    def check(self):
        for path in self.source_files():
            if not path.is_file():
                raise FileNotFoundError(f"Missing source file: {path}")
        list(self.wheel_files())
        self.options({"target": "native"}, editable=True)
        # Validate metadata and entry points without invoking Zig.
        list(self.dist_info(self.options().target.tag))

    def licenses(self):
        files = list(self.metadata.license_files or [])
        if legacy := getattr(self.metadata.license, "file", None):
            files.append(legacy)
        return [self._check_path(relative(path)) for path in files]

    def dist_info(self, tag):
        tags = "".join(f"Tag: {item}\n" for item in sorted(parse_tag(tag), key=str))
        yield "METADATA", self.metadata.as_rfc822().as_bytes()
        yield (
            "WHEEL",
            (
                f"Wheel-Version: 1.0\nGenerator: zigforge {__version__}\n"
                f"Root-Is-Purelib: false\n{tags}"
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

    def wheel_files(self):
        seen = {}
        for path in select(sources(self.package), self.config.patterns, "wheel"):
            self._check_path(path)
            name = path.relative_to(self.source) if path.is_relative_to(self.source) else path
            if name.parts[0].endswith((".dist-info", ".data")):
                raise ValueError(f"Reserved wheel destination: {name}")
            if name in seen:
                raise ValueError(f"Conflicting wheel files: {seen[name]} and {path}")
            seen[name] = path
            yield path, name.as_posix()

    def source_files(self, *, exclude=None):
        paths = {Path("pyproject.toml"), *self.licenses()}
        if self.build_file is None:
            paths.add(self.entry_point())
        else:
            paths.add(self.build_file)
            manifest = self.build_file.with_name(self.build_file.name + ".zon")
            helper = self.build_file.with_name("zigforge.zig")
            paths.update(path for path in (manifest, helper) if path.is_file())
            if "root-source-file" in self.config.base:
                paths.add(self._check_path(self.config.root_source))
        if self.metadata.readme and self.metadata.readme.file:
            paths.add(relative(self.metadata.readme.file))
        candidates = set(sources(self.package))
        candidates.update(sources(Path("src")))
        paths.update(select(candidates, self.config.patterns, "sdist"))
        for path in self.config.backend_paths:
            paths.update(sources(relative(path) / "zigforge"))
        paths.discard(Path("PKG-INFO"))
        for path in sorted(paths):
            if path.absolute() != exclude:
                yield self._check_path(path)
