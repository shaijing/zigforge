"""Check wheel integrity locally and delegate native dependency analysis to uv tools."""

import csv
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
from dataclasses import dataclass
from email.parser import BytesParser
from io import TextIOWrapper
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile

from packaging.tags import parse_tag
from packaging.utils import canonicalize_name, parse_wheel_filename
from packaging.version import Version
from wheel.wheelfile import WheelError, WheelFile

from .universal import verify_macos


@dataclass(frozen=True)
class Report:
    filename: str
    name: str
    version: str
    tags: list[str]
    files: int
    size: int
    binaries: list[str]


def _contents(wheel):
    entries = {}
    for info in wheel.infolist():
        name = info.filename
        if (
            "\\" in name
            or ":" in name
            or stat.S_ISLNK(info.external_attr >> 16)
            or any(part in {"", ".", ".."} for part in name.removesuffix("/").split("/"))
        ):
            raise ValueError(f"Unsafe wheel path: {name}")
        if not info.is_dir():
            if name in entries:
                raise ValueError(f"Duplicate wheel entry: {name}")
            entries[name] = info.file_size

    recorded = set()
    with wheel.open(wheel.record_path) as stream:
        for path, digest, size in csv.reader(TextIOWrapper(stream, encoding="utf-8", newline="")):
            if path not in entries or path in recorded:
                raise ValueError(f"Unknown or duplicate RECORD path: {path}")
            recorded.add(path)
            if path == wheel.record_path:
                if digest or size:
                    raise ValueError("RECORD cannot include its own digest or size")
                continue
            if size != str(entries[path]):
                raise ValueError(f"Invalid RECORD size: {path}")
            # WheelFile verifies the digest as each member is read.
            with wheel.open(path) as member:
                while member.read(1024 * 1024):
                    pass
    missing = entries.keys() - recorded - {wheel.record_path + ext for ext in (".jws", ".p7s")}
    if missing:
        raise ValueError(f"File missing from RECORD: {min(missing)}")
    return entries


def _check_architecture(wheel, entries, platform):
    machines = {"win_amd64": 0x8664, "win_arm64": 0xAA64}
    for name, size in entries.items():
        suffix = Path(name).suffix.lower()
        if platform.startswith("macosx_") and suffix in (".so", ".dylib"):
            with wheel.open(name) as stream:
                verify_macos(stream, size, platform)
        elif platform in machines and suffix in (".pyd", ".dll"):
            with wheel.open(name) as stream:
                dos = stream.read(64)
                if len(dos) != 64 or dos[:2] != b"MZ":
                    raise ValueError(f"Invalid PE file: {name}")
                offset = struct.unpack_from("<I", dos, 60)[0]
                if not 64 <= offset <= size - 6:
                    raise ValueError(f"Invalid PE file: {name}")
                stream.seek(offset)
                if stream.read(6) != struct.pack("<4sH", b"PE\0\0", machines[platform]):
                    raise ValueError(f"PE architecture does not match {platform}: {name}")
        elif platform.startswith(("manylinux", "musllinux_", "linux_")) and suffix == ".so":
            for arch, machine in (("x86_64", 62), ("aarch64", 183)):
                if platform.endswith("_" + arch):
                    with wheel.open(name) as stream:
                        header = stream.read(20)
                    if (
                        len(header) != 20
                        or header[:6] != b"\x7fELF\x02\x01"
                        or struct.unpack_from("<HH", header, 16) != (3, machine)
                    ):
                        raise ValueError(f"Expected a {arch} ELF shared object: {name}")


def inspect_wheel(path: Path) -> Report:
    name, version, _, tags = parse_wheel_filename(path.name)
    try:
        with WheelFile(path) as wheel:
            entries = _contents(wheel)
            for platform in {tag.platform for tag in tags}:
                _check_architecture(wheel, entries, platform)
            prefix = wheel.dist_info_path + "/"
            metadata = BytesParser().parsebytes(wheel.read(prefix + "METADATA"))
            headers = BytesParser().parsebytes(wheel.read(prefix + "WHEEL"))
    except (BadZipFile, WheelError, KeyError, csv.Error, ValueError) as exc:
        raise ValueError(f"Invalid wheel {path.name}: {exc}") from exc
    if (
        canonicalize_name(metadata.get("Name", "")) != name
        or Version(metadata.get("Version", "")) != version
    ):
        raise ValueError(f"Wheel METADATA does not match {path.name}")
    if not headers.get("Wheel-Version", "").startswith("1.") or headers.get(
        "Root-Is-Purelib", ""
    ).lower() not in {"true", "false"}:
        raise ValueError(f"Invalid WHEEL headers in {path.name}")
    declared = {tag for value in headers.get_all("Tag", []) for tag in parse_tag(value)}
    if tags != declared:
        raise ValueError(f"WHEEL tags do not match {path.name}")
    binaries = sorted(
        n for n in entries if re.search(r"\.(?:pyd|dll|dylib|so(?:\.\d+)*)$", n, re.IGNORECASE)
    )
    if binaries and any(tag.platform == "any" for tag in tags):
        raise ValueError("A platform-independent wheel contains native libraries")
    return Report(
        path.name,
        name,
        str(version),
        sorted(map(str, tags)),
        len(entries),
        sum(entries.values()),
        binaries,
    )


def _platform(report):
    platforms = {tag.rsplit("-", 1)[1] for tag in report.tags}
    hosts = set()
    for platform in platforms:
        if platform.startswith(("manylinux", "linux_", "musllinux")):
            hosts.add("linux")
        elif platform.startswith("macosx_"):
            hosts.add("darwin")
        elif platform.startswith("win"):
            hosts.add("win32")
        elif platform != "any":
            raise ValueError(f"Unsupported wheel platform: {platform}")
    if hosts and hosts != {sys.platform}:
        raise ValueError(f"Run native wheel auditing on the target OS ({', '.join(sorted(hosts))})")
    return platforms


def _linux_policy(platform):
    for alias, minor in (("manylinux1_", 5), ("manylinux2010_", 12), ("manylinux2014_", 17)):
        if platform.startswith(alias):
            platform = platform.replace(alias, f"manylinux_2_{minor}_", 1)
    match = re.fullmatch(r"(manylinux|musllinux)_(\d+)_(\d+)_(.+)", platform)
    if match:
        family, major, minor, arch = match.groups()
        return family, arch, (int(major), int(minor))
    raise ValueError(f"Unrecognized Linux policy: {platform}")


def _auditwheel(repair=False):
    command = ["uvx"]
    if repair and not shutil.which("patchelf"):
        command.extend(["--with", "patchelf"])
    return [*command, "--from", "auditwheel>=6.8.2,<7", "auditwheel"]


def _linux_check(path, platforms):
    data = json.loads(
        subprocess.check_output([*_auditwheel(), "show", "--json", str(path)], text=True)
    )
    if data.get("external_libs"):
        raise ValueError("Unbundled libraries: " + ", ".join(sorted(data["external_libs"])))
    actual = data.get("overall_tag", "")
    if not actual or data.get("unsupported_isa"):
        raise ValueError(f"Cannot confirm the CPU or platform compatibility of {path.name}")
    for claimed in platforms:
        if claimed.startswith("linux_"):
            if not actual.endswith("_" + claimed.removeprefix("linux_")):
                raise ValueError(f"Expected {claimed}, auditwheel reported {actual}")
            continue
        family, arch, minimum = _linux_policy(claimed)
        if actual.startswith("linux_"):
            raise ValueError(f"Expected {claimed}, auditwheel reported {actual}")
        found, machine, required = _linux_policy(actual)
        if (family, arch) != (found, machine) or required > minimum:
            raise ValueError(f"Expected {claimed}, auditwheel reported {actual}")


def _rewrite(path, directory, platforms):
    if sys.platform == "linux":
        command = [*_auditwheel(repair=True), "repair"]
        policies = [p for p in platforms if not p.startswith("linux_")]
        if policies:
            policy = min(policies, key=_linux_policy)
            if policy.startswith("musllinux_"):
                # Explicit policy choices are limited to the host libc and architecture.
                # Infer musl from the input and recheck the original policy after repair.
                command.extend(["--plat", "auto", "--no-update-tags"])
            else:
                command.extend(["--plat", policy, "--only-plat", "--no-update-tags"])
    elif sys.platform == "darwin":
        command = ["uvx", "--from", "delocate", "delocate-wheel"]
    else:
        command = ["uvx", "delvewheel", "repair"]
    subprocess.run([*command, "-w", str(directory), str(path)], check=True, stdout=sys.stderr)
    wheels = list(directory.glob("*.whl"))
    if len(wheels) != 1:
        raise RuntimeError(f"Expected one repaired wheel, got {len(wheels)}")
    return wheels[0]


def check_native(path, report):
    platforms = _platform(report)
    if platforms == {"any"}:
        return
    if sys.platform == "linux":
        _linux_check(path.resolve(), platforms)
    else:
        # Both tools report missing dependencies during repair. Run in a disposable
        # directory and reject wheels which need bundled libraries or new tags.
        with TemporaryDirectory() as tmp:
            checked = inspect_wheel(_rewrite(path.resolve(), Path(tmp), platforms))
            if checked.tags != report.tags or checked.binaries != report.binaries:
                raise ValueError(f"{path.name} needs repair to bundle dependencies or update tags")


def repair_wheel(path: Path, output: Path, *, preserve_tags=False) -> Path:
    report = inspect_wheel(path)
    platforms = _platform(report)
    if platforms == {"any"}:
        raise ValueError("A pure Python wheel does not need repair")
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.resolve()) as tmp:
        repaired = _rewrite(path.resolve(), Path(tmp), platforms)
        result = inspect_wheel(repaired)
        if (result.name, result.version) != (report.name, report.version):
            raise ValueError("Repair changed the distribution name or version")
        if preserve_tags and repaired.name != path.name:
            raise ValueError("Repair changed the requested wheel tags")
        check_native(repaired, result)
        destination = output / repaired.name
        if destination.resolve() == path.resolve():
            raise ValueError("Repair requires a separate output directory")
        os.replace(repaired, destination)
        return destination
