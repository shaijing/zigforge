"""Create a small, buildable CPython extension project."""

import keyword
from importlib.resources import files
from pathlib import Path

from packaging.utils import canonicalize_name

from . import __version__
from .abi import ABI, NATIVE
from .buildscript import write_build


def init(
    directory: Path, name: str | None = None, *, build_zig: bool = False, abi: ABI = NATIVE
) -> None:
    directory = directory.resolve()
    name = canonicalize_name(name if name is not None else directory.name, validate=True)
    package = name.replace("-", "_")
    if not package.isidentifier() or keyword.iskeyword(package):
        raise ValueError(f"Invalid Python package name {package!r}. Specify --name.")
    if directory.exists() and any(directory.iterdir()):
        raise ValueError(f"Directory is not empty: {directory}")
    templates = files("zigforge") / "templates"
    stable = f'\nabi = "{abi.name}"\nminimum-python = "3.{abi.minimum}"' if abi.minimum else ""
    sources = {
        "pyproject.toml": f'''[project]
name = "{name}"
version = "0.1.0"
requires-python = ">=3.{abi.minimum or 10}"

[build-system]
requires = ["zigforge=={__version__}"]
build-backend = "zigforge"

[tool.zigforge]
module-name = "{package}._native"
python-source = "src"{stable}

[tool.uv]
cache-keys = [
    {{ file = "pyproject.toml" }},
    {{ file = "build.zig*" }},
    {{ file = "zigforge.zig" }},
    {{ file = "src/**/*.zig" }},
]
''',
        "src/main.zig": (templates / "main.zig").read_text(encoding="utf-8"),
        f"src/{package}/__init__.py": 'from ._native import hello\n\n__all__ = ["hello"]\n',
        ".gitattributes": "*.zig text eol=lf\n*.zon text eol=lf\n",
        ".gitignore": ".venv/\n__pycache__/\n*.so\n*.pyd\n.zig-cache/\nzig-out/\ndist/\n",
    }
    if abi.name == "abi3t":
        sources[".python-version"] = f"3.{abi.minimum}t\n"
    for relative, content in sources.items():
        path = directory / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(content)
    if build_zig:
        write_build(directory)
