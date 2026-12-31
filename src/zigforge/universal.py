"""Create a two-slice universal Mach-O without requiring Xcode on the build host."""

import shutil
import struct
from pathlib import Path

# Apple's mach-o/fat.h uses big-endian 32-bit offsets and power-of-two alignment.
_FAT_MAGIC = 0xCAFEBABE
_MH_MAGIC_64 = 0xFEEDFACF
_CPU_TYPES = (0x01000007, 0x0100000C)  # x86_64, arm64
_HEADER = struct.Struct(">II")
_ARCH = struct.Struct(">IIIII")
_ALIGN = 14  # 16 KiB also satisfies the Intel 4 KiB requirement.


def _thin_header(stream):
    header = stream.read(32)
    if len(header) != 32:
        raise ValueError("Incomplete Mach-O header")
    magic, cpu, subtype, kind = struct.unpack_from("<IIII", header)
    if magic != _MH_MAGIC_64 or kind not in (6, 8):  # MH_DYLIB / MH_BUNDLE
        raise ValueError("Expected a 64-bit Mach-O shared library or bundle")
    return cpu, subtype


def combine(intel: Path, arm: Path, output: Path) -> None:
    """Keep thin binaries byte-for-byte intact, including embedded code signatures."""
    entries = []
    offset = _HEADER.size + 2 * _ARCH.size
    for path, expected in zip((intel, arm), _CPU_TYPES):
        with path.open("rb") as stream:
            cpu, subtype = _thin_header(stream)
        if cpu != expected:
            raise ValueError(f"Unexpected Mach-O architecture in {path.name}")
        offset = (offset + (1 << _ALIGN) - 1) & -(1 << _ALIGN)
        size = path.stat().st_size
        if offset + size >= 1 << 32:
            raise ValueError("Universal2 extension exceeds the 32-bit fat Mach-O size limit")
        entries.append((cpu, subtype, offset, size, _ALIGN))
        offset += size

    with output.open("wb") as stream:
        stream.write(_HEADER.pack(_FAT_MAGIC, len(entries)))
        for entry in entries:
            stream.write(_ARCH.pack(*entry))
        for path, entry in zip((intel, arm), entries):
            stream.seek(entry[2])
            with path.open("rb") as source:
                shutil.copyfileobj(source, stream)
    output.chmod(intel.stat().st_mode & 0o777)


def verify_universal(stream, size):
    """Check bounds, alignment and CPU identifiers in both layers of the file."""
    start = _HEADER.size + 2 * _ARCH.size
    data = stream.read(start)
    if len(data) != start or _HEADER.unpack_from(data) != (_FAT_MAGIC, 2):
        raise ValueError("Expected a universal2 Mach-O containing two slices")
    seen = set()
    entries = _ARCH.iter_unpack(data[_HEADER.size :])
    for cpu, subtype, offset, length, align in sorted(entries, key=lambda item: item[2]):
        if (
            cpu in seen
            or cpu not in _CPU_TYPES
            or offset < start
            or length < 32
            or offset + length > size
            or align > 31
            or offset % (1 << align)
        ):
            raise ValueError("Invalid universal2 Mach-O slice table")
        stream.seek(offset)
        if _thin_header(stream) != (cpu, subtype):
            raise ValueError("Mach-O slice does not match its universal2 header")
        seen.add(cpu)
        start = offset + length


def verify_macos(stream, size, platform):
    """A single-architecture wheel may also carry a universal library."""
    if platform.endswith("_universal2"):
        verify_universal(stream, size)
        return
    arch = next(
        (i for i, name in enumerate(("x86_64", "arm64")) if platform.endswith("_" + name)), None
    )
    if arch is None:
        return
    magic = stream.read(4)
    stream.seek(0)
    if magic == struct.pack(">I", _FAT_MAGIC):
        verify_universal(stream, size)
    elif _thin_header(stream)[0] != _CPU_TYPES[arch]:
        raise ValueError(f"Mach-O architecture does not match {platform}")
