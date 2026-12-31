"""Validate project configuration and resolve build settings for one wheel."""

import re
from dataclasses import dataclass
from pathlib import Path

from .abi import ABI
from .targets import Target, parse_target, resolve

OPTIMIZATIONS = ("Debug", "ReleaseFast", "ReleaseSafe", "ReleaseSmall")
AUDIT_MODES = ("skip", "check", "repair")
BUILD_OPTIONS = (
    "incremental",
    "abi",
    "minimum-python",
    "target",
    "headers",
    "cpu",
    "optimize",
    "strip",
    "audit",
)
FILE_OPTIONS = (
    "include",
    "exclude",
    "wheel-include",
    "wheel-exclude",
    "sdist-include",
    "sdist-exclude",
)
_PROFILE_KEYS = {"cpu", "optimize", "zig-options", "strip"}
_RESERVED = {
    "limited-api",
    "abi3t",
    "strip",
    "target",
    "cpu",
    "optimize",
    "python",
    "python-include",
    "python-lib",
    "extension-suffix",
}


def relative(path):
    path = Path(path)
    if path.anchor or ".." in path.parts:
        raise ValueError(f"Expected a project-relative path, got {path}")
    return path


def table(value, name, keys):
    if not isinstance(value, dict):
        raise TypeError(f"[{name}] must be a table")
    unknown = value.keys() - keys
    if unknown:
        raise ValueError(f"Unknown [{name}] option: {min(unknown)}")
    return value


def strings(value, name):
    if not isinstance(value, list) or not all(isinstance(p, str) and p.strip() for p in value):
        raise ValueError(f"{name} must be a list of non-empty strings")
    return value


def _string(value, key):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} must be a non-empty string")
    if key == "audit" and value not in AUDIT_MODES:
        raise ValueError("audit must be skip, check or repair")
    if key == "optimize" and value not in OPTIMIZATIONS:
        raise ValueError(
            f"Invalid optimize value {value!r}. Expected one of {', '.join(OPTIMIZATIONS)}"
        )
    return value


def _profile(data):
    if "strip" in data and not isinstance(data["strip"], bool):
        raise TypeError("strip must be a boolean")
    for key in ("optimize", "cpu"):
        if key in data:
            _string(data[key], key)
    options = data.get("zig-options", {})
    if not isinstance(options, dict):
        raise TypeError("zig-options must be a table")
    for key, value in options.items():
        if key in _RESERVED or not re.fullmatch(r"[A-Za-z0-9_][\w.-]*", key):
            raise ValueError(f"Invalid or reserved zig-options key: {key}")
        if not isinstance(value, (str, int, bool)):
            raise TypeError(f"zig-options.{key} must be a string, integer or boolean")
    return data


@dataclass(frozen=True)
class Options:
    target: Target
    cpu: str
    optimize: str
    headers: Path
    zig_options: dict
    strip: bool | None
    audit: str
    incremental: bool = False


class Config:
    def __init__(self, data):
        tools = data.get("tool", {})
        if not isinstance(tools, dict) or "zigforge" not in tools:
            raise ValueError("Missing [tool.zigforge] table in pyproject.toml")
        self.base = table(
            tools["zigforge"],
            "tool.zigforge",
            {
                *BUILD_OPTIONS,
                "module-name",
                "python-source",
                *FILE_OPTIONS,
                "build-file",
                "root-source-file",
                "build-step",
                "zig-version",
                "zig-options",
                "develop",
                "release",
                "matrix",
            },
        )
        base = self.base
        self.abi = ABI.parse(base.get("abi", "native"), base.get("minimum-python"))
        if not isinstance(base.get("incremental", False), bool):
            raise TypeError("incremental must be a boolean")
        _profile(base)
        self.profiles = {
            key: _profile(
                table(
                    base.get(key, {}),
                    f"tool.zigforge.{key}",
                    _PROFILE_KEYS | ({"audit"} if key == "release" else set()),
                )
            )
            for key in ("release", "develop")
        }
        if "audit" in self.profiles["release"]:
            _string(self.profiles["release"]["audit"], "audit")
        for key in ("headers", "target", "zig-version", "audit"):
            if key in base:
                _string(base[key], key)
        self.matrix = table(
            base.get("matrix", {}), "tool.zigforge.matrix", {"python", "targets", "jobs"}
        )
        for key in ("python", "targets"):
            if key in self.matrix and not strings(self.matrix[key], f"matrix.{key}"):
                raise ValueError(f"matrix.{key} cannot be empty")
        jobs = self.matrix.get("jobs", 1)
        if isinstance(jobs, bool) or not isinstance(jobs, int) or jobs < 1:
            raise ValueError("matrix.jobs must be a positive integer")
        for target in self.matrix.get("targets", []):
            if target != "all":
                parse_target(target)
        self.zig_version = base.get("zig-version")
        self.build_file = relative(_string(base.get("build-file", "build.zig"), "build-file"))
        self.root_source = relative(
            _string(base.get("root-source-file", "src/main.zig"), "root-source-file")
        )
        if self.root_source.suffix != ".zig":
            raise ValueError("root-source-file must name a Zig source file")
        self.build_step = _string(base.get("build-step", "extension"), "build-step")
        if self.build_step.startswith("-"):
            raise ValueError("build-step must be a Zig step name")
        parts = _string(base.get("module-name"), "module-name").split(".")
        if len(parts) < 2 or not all(part.isidentifier() for part in parts):
            raise ValueError("module-name must be a dotted name such as 'package._native'")
        self.module = Path(*parts)
        self.source = relative(_string(base.get("python-source", "python"), "python-source"))
        self.patterns = {}
        for key in FILE_OPTIONS:
            patterns = strings(base.get(key, []), key)
            for pattern in patterns:
                if not relative(pattern).parts or any(
                    "**" in part and part != "**" for part in Path(pattern).parts
                ):
                    raise ValueError(f"Invalid {key} glob: {pattern}")
            self.patterns[key] = patterns
        build = data.get("build-system", {})
        if not isinstance(build, dict):
            raise TypeError("[build-system] must be a table")
        if build.get("build-backend") != "zigforge":
            raise ValueError('Set build-backend = "zigforge" in [build-system]')
        self.backend_paths = strings(build.get("backend-path", []), "backend-path")

    def policy(self, settings):
        def value(key, default):
            item = settings.get(key, default)
            return item[0] if isinstance(item, list) and len(item) == 1 else item

        name = value("abi", self.abi.name)
        minimum = self.base.get("minimum-python") if name == self.abi.name else None
        return ABI.parse(name, value("minimum-python", minimum))

    def options(self, settings=None, *, editable=False):
        profile = self.profiles["develop" if editable else "release"]

        def setting(key, default):
            value = (settings or {}).get(key, profile.get(key, self.base.get(key, default)))
            if isinstance(value, list) and len(value) == 1:
                value = value[0]
            return value

        def option(key, default):
            return _string(setting(key, default), key)

        def boolean(key, default):
            value = setting(key, default)
            if isinstance(value, str) and value.lower() in ("true", "false"):
                return value.lower() == "true"
            if value is not None and not isinstance(value, bool):
                raise ValueError(f"{key} must be true or false")
            return value

        target = resolve(option("target", "native"), policy=self.policy(settings or {}))
        if editable and target.cross:
            raise ValueError("Editable installs require a native target")
        return Options(
            target=target,
            strip=boolean("strip", None),
            incremental=boolean("incremental", False),
            audit="skip" if editable else option("audit", "skip"),
            cpu=option("cpu", "baseline"),
            optimize=option("optimize", "ReleaseFast"),
            headers=Path(option("headers", "~/.cache/zigforge")).expanduser().resolve(),
            zig_options={**self.base.get("zig-options", {}), **profile.get("zig-options", {})},
        )
