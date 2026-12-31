"""Reuse compiled binaries locally. Always repackage and audit the requested wheel."""

import hashlib
import os
import shutil
import sys
import sysconfig
from tempfile import TemporaryDirectory

from ._version import __version__


def _digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.digest()


def fingerprint(project, options, zig, version):
    # uv creates fresh isolated environments. Identify the underlying CPython installation.
    inputs = (
        __version__,
        project.root,
        sys.version,
        sys.base_prefix,
        sysconfig.get_path("include"),
        sysconfig.get_config_var("SOABI"),
        zig,
        version,
        options,
        {
            k: os.getenv(k)
            for k in ("ZIG_LIB_DIR", "SDKROOT", "MACOSX_DEPLOYMENT_TARGET", "CFLAGS", "LDFLAGS")
        },
    )
    key = hashlib.sha256(repr(inputs).encode())
    for path in project.source_files():
        key.update(os.fsencode(path) + b"\0")
        key.update(_digest(path))
    return key.hexdigest()


def cached_build(project, options, zig, version, prefix, build):
    cache = project.root / ".zig-cache" / "zigforge"
    if cache.is_symlink() or cache.parent.is_symlink():
        raise ValueError(f"Refusing to use linked build cache: {cache}")
    cache.mkdir(parents=True, exist_ok=True)
    key = fingerprint(project, options, zig, version)
    cached = cache / key
    if cached.is_file() and not cached.is_symlink():
        output = prefix / (project.module.name + options.target.suffix)
        shutil.copy2(cached, output)
        return output
    binary = build()
    # A watch cycle can see another edit while Zig is still compiling.
    if key == fingerprint(project, options, zig, version):
        with TemporaryDirectory(dir=cache) as tmp:
            staged = shutil.copy2(binary, tmp)
            os.replace(staged, cached)
    return binary
