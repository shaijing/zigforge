"""Derive the Zig target, CPython extension suffix and wheel tag together."""

import platform
import re
import shutil
import subprocess
import sys
import sysconfig
from dataclasses import dataclass
from pathlib import Path

from packaging.tags import cpython_tags, platform_tags

from .abi import ABI, NATIVE


@dataclass(frozen=True)
class Target:
    zig: str
    tag: str
    suffix: str
    distribution: str | None = None
    slices: tuple[str, ...] = ()
    abi: ABI = NATIVE

    @property
    def cross(self) -> bool:
        return bool(self.distribution or self.slices)

    def headers(self, cache: Path) -> list[str]:
        """Let build.zig query the active Python for native builds."""
        if self.slices:
            raise ValueError("Resolve headers separately for each universal2 slice")
        if self.distribution is None:
            return []
        version = platform.python_version()
        key = f"cpython-{version}-{self.distribution}"
        root = cache / key
        if not root.is_dir():
            uv = shutil.which("uv")
            if not uv:
                raise RuntimeError(f"Install uv or supply {root} for cross-compilation")
            subprocess.run(
                [uv, "python", "install", "--no-bin", "--install-dir", str(cache), key],
                check=True,
                stdout=sys.stderr,
            )
        include = root / "include"
        flags = []
        if self.distribution.startswith("windows-"):
            library = root / "libs" / f"python{sys.version_info.major}{sys.version_info.minor}.lib"
            if self.abi.minimum:
                library = root / "libs" / ("python3t.lib" if self.abi.threaded else "python3.lib")
            if not library.is_file():
                raise FileNotFoundError(library)
            flags.append(f"-Dpython-lib={library}")
        else:
            include /= f"python{sys.version_info.major}.{sys.version_info.minor}"
        if not (include / "Python.h").is_file():
            raise FileNotFoundError(include / "Python.h")
        return [f"-Dpython-include={include}", *flags]


def _host():
    if sys.platform == "linux":
        family = sysconfig.get_config_var("MULTIARCH")
        if family in {"x86_64-linux-musl", "aarch64-linux-musl"}:
            # PEP 656 excludes static interpreters and older musl runtimes.
            arch = family.split("-")[0]
            if f"musllinux_1_2_{arch}" not in platform_tags():
                return None
        return family
    if sys.platform == "darwin":
        return {"arm64": "aarch64-macos", "x86_64": "x86_64-macos"}.get(platform.machine())
    if sys.platform == "win32":
        return {"win-amd64": "x86_64-windows-gnu", "win-arm64": "aarch64-windows-gnu"}.get(
            sysconfig.get_platform().lower()
        )
    return None


ALL_TARGETS = (
    "x86_64-linux-gnu.2.28",
    "aarch64-linux-gnu.2.28",
    "x86_64-linux-musl",
    "aarch64-linux-musl",
    "x86_64-macos.12.0",
    "aarch64-macos.12.0",
    "universal2-macos.12.0",
    "x86_64-windows-gnu",
    "aarch64-windows-gnu",
)


@dataclass(frozen=True)
class Platform:
    zig: str
    wheel: str
    distribution: str | None
    suffix: str
    slices: tuple[str, ...] = ()

    @property
    def cross(self) -> bool:
        return bool(self.distribution or self.slices)

    def supports(self, version: tuple[int, int]) -> bool:
        return self.wheel != "win_arm64" or version >= (3, 11)


def parse_target(request: str) -> Platform:
    """Normalize a platform without assuming the CLI's Python ABI."""
    host = _host()
    native = request == "native"
    if native:
        request = host or ""
    elif request in {"universal2", "macos-universal2", "universal2-apple-darwin"}:
        request = "universal2-macos"
    elif request == "arm64-windows-gnu":
        request = "aarch64-windows-gnu"
    if match := re.fullmatch(r"(x86_64|aarch64)-linux-gnu(?:\.2\.(\d+))?", request):
        arch, minor = match.groups()
        minor = int(minor or 28)
        if minor < 17:
            raise ValueError("Linux builds require glibc 2.17 or newer")
        family = f"{arch}-linux-gnu"
        zig = f"{family}.2.{minor}"
        wheel = f"manylinux_2_{minor}_{arch}"
        suffix = ".cpython-{abi}-" + family + ".so"
        distribution = f"linux-{arch}-gnu"
    elif match := re.fullmatch(r"(x86_64|aarch64)-linux-musl(?:\.1\.2)?", request):
        arch = match.group(1)
        family = zig = f"{arch}-linux-musl"
        wheel = f"musllinux_1_2_{arch}"
        suffix = ".cpython-{abi}-" + family + ".so"
        distribution = f"linux-{arch}-musl"
    elif match := re.fullmatch(
        r"(x86_64|aarch64|universal2)-macos(?:\.(\d+)\.0)?(?:-none)?", request
    ):
        arch, major = match.groups()
        major = int(major or 12)
        if major < 11:
            raise ValueError("macOS builds require macOS 11 or newer")
        if arch == "universal2":
            return Platform(
                f"universal2-macos.{major}.0",
                f"macosx_{major}_0_universal2",
                None,
                ".cpython-{abi}-darwin.so",
                (f"x86_64-macos.{major}.0", f"aarch64-macos.{major}.0"),
            )
        family = f"{arch}-macos"
        zig = f"{family}.{major}.0-none"
        wheel = f"macosx_{major}_0_{'arm64' if arch == 'aarch64' else arch}"
        suffix = ".cpython-{abi}-darwin.so"
        distribution = f"macos-{arch}-none"
    elif match := re.fullmatch(r"(x86_64|aarch64)-windows-gnu", request):
        arch = match.group(1)
        family = zig = request
        wheel = "win_arm64" if arch == "aarch64" else "win_amd64"
        suffix = ".cp{abi}-" + wheel + ".pyd"
        distribution = f"windows-{arch}-none"
    elif native:
        # Leave other native architectures and libc variants to the host.
        family = host
        zig = "native"
        wheel = sysconfig.get_platform().replace("-", "_").replace(".", "_")
    else:
        raise ValueError(f"Unsupported Zig target: {request!r}")

    if family == host:
        return Platform(zig, wheel, None, sysconfig.get_config_var("EXT_SUFFIX"))
    return Platform(zig, wheel, distribution, suffix)


def resolve(request: str = "native", *, policy: ABI = NATIVE) -> Target:
    if sys.implementation.name != "cpython" or sys.version_info < (3, 10):
        raise RuntimeError("zigforge requires CPython 3.10 or later")
    spec = parse_target(request)
    abi = f"{sys.version_info.major}{sys.version_info.minor}"
    tag = next(cpython_tags(platforms=[spec.wheel]))
    if not spec.supports(sys.version_info[:2]):
        raise ValueError("Windows ARM64 requires CPython 3.11 or later")
    if spec.cross and tag.abi != f"cp{abi}":
        raise ValueError("Cross-compilation requires a standard, non-debug CPython interpreter")
    if policy.minimum:
        if not policy.supports(
            sys.version_info.minor, bool(sysconfig.get_config_var("Py_GIL_DISABLED"))
        ):
            raise ValueError(
                f"{policy.name} requires a compatible CPython >= 3.{policy.minimum} (abi3 requires the GIL)"
            )
        if sysconfig.get_config_var("Py_DEBUG"):
            raise ValueError("Stable ABI builds require a non-debug interpreter")
        return Target(
            spec.zig,
            policy.tag(spec.wheel),
            policy.suffix(spec.wheel),
            spec.distribution,
            spec.slices,
            policy,
        )
    return Target(spec.zig, str(tag), spec.suffix.format(abi=abi), spec.distribution, spec.slices)
