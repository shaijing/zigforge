"""Derive the Zig target, CPython extension suffix and wheel tag together."""

import platform
import re
import shutil
import subprocess
import sys
import sysconfig
from dataclasses import dataclass
from pathlib import Path

from packaging.tags import cpython_tags


@dataclass(frozen=True)
class Target:
    zig: str
    tag: str
    suffix: str
    distribution: str | None = None

    def headers(self, cache: Path) -> list[str]:
        """Let build.zig query the active Python for native builds."""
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
            )
        include = root / "include"
        flags = []
        if self.distribution.startswith("windows-"):
            library = root / "libs" / f"python{sys.version_info.major}{sys.version_info.minor}.lib"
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
        return sysconfig.get_config_var("MULTIARCH")
    if sys.platform == "darwin":
        return {"arm64": "aarch64-macos", "x86_64": "x86_64-macos"}.get(platform.machine())
    if sys.platform == "win32" and sysconfig.get_platform() == "win-amd64":
        return "x86_64-windows-gnu"
    return None


def resolve(request: str = "native") -> Target:
    if sys.implementation.name != "cpython" or sys.version_info < (3, 10):
        raise RuntimeError("zigbuild-python requires CPython 3.10 or later")
    host = _host()
    native = request == "native"
    if native:
        request = host or ""
    abi = f"{sys.version_info.major}{sys.version_info.minor}"
    if match := re.fullmatch(r"(x86_64|aarch64)-linux-gnu(?:\.2\.(\d+))?", request):
        arch, minor = match.groups()
        minor = int(minor or 28)
        if minor < 17:
            raise ValueError("Linux builds require glibc 2.17 or newer")
        family = f"{arch}-linux-gnu"
        zig = f"{family}.2.{minor}"
        wheel = f"manylinux_2_{minor}_{arch}"
        suffix = f".cpython-{abi}-{family}.so"
        distribution = f"linux-{arch}-gnu"
    elif match := re.fullmatch(r"(x86_64|aarch64)-macos(?:\.(\d+)\.0)?(?:-none)?", request):
        arch, major = match.groups()
        major = int(major or 12)
        if major < 11:
            raise ValueError("macOS builds require macOS 11 or newer")
        family = f"{arch}-macos"
        zig = f"{family}.{major}.0-none"
        wheel = f"macosx_{major}_0_{'arm64' if arch == 'aarch64' else arch}"
        suffix = f".cpython-{abi}-darwin.so"
        distribution = f"macos-{arch}-none"
    elif request == "x86_64-windows-gnu":
        family = zig = request
        wheel = "win_amd64"
        suffix = f".cp{abi}-win_amd64.pyd"
        distribution = "windows-x86_64-none"
    elif native:
        # Leave other native architectures and libc variants to the host.
        family = host
        zig = "native"
        wheel = sysconfig.get_platform().replace("-", "_").replace(".", "_")
    else:
        raise ValueError(f"Unsupported Zig target: {request!r}")

    tag = next(cpython_tags(platforms=[wheel]))
    if family == host:
        return Target(zig, str(tag), sysconfig.get_config_var("EXT_SUFFIX"))
    if tag.abi != f"cp{abi}":
        raise ValueError("Cross-compilation requires a standard, non-debug CPython interpreter")
    return Target(zig, str(tag), suffix, distribution)
