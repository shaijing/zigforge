"""Render one Zig build script for temporary builds and editable project files."""

from importlib.resources import files
from pathlib import Path


def _literal(text: str) -> str:
    """Escape paths and step names as Zig string literals, including Windows paths."""
    return (
        '"'
        + "".join(
            f"\\x{ord(char):02x}" if ord(char) < 32 or char in '"\\' else char for char in text
        )
        + '"'
    )


def write_build(
    directory: Path,
    *,
    name: str = "_native",
    source: Path = Path("src/main.zig"),
    step: str = "extension",
    helper_only: bool = False,
):
    """Use absolute sources for temporary builds and relocatable paths for exports."""
    helper = directory / "zigforge.zig"
    script = directory / "build.zig"
    paths = [helper] if helper_only else [helper, script]
    for path in paths:
        if path.exists() or path.is_symlink():
            raise FileExistsError(f"Refusing to overwrite {path}")
    with helper.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write((files("zigforge") / "zig" / "zigforge.zig").read_text(encoding="utf-8"))
    if helper_only:
        return
    if source.is_absolute():
        root = f".{{ .cwd_relative = {_literal(str(source))} }}"
    else:
        root = f"b.path({_literal(source.as_posix())})"
    custom_step = "" if step == "extension" else f"\n        .step_name = {_literal(step)},"
    with script.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(f"""const std = @import("std");
const zigforge = @import("zigforge.zig");

pub fn build(b: *std.Build) void {{
    const ext = zigforge.addExtension(b, .{{
        .name = {_literal(name)},
        .root_source_file = {root},{custom_step}
    }});
    zigforge.installExtension(b, ext);
}}
""")
