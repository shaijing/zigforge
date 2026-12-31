# zigbuild-python

A PEP 517 and PEP 660 backend for a Python package with one Zig CPython extension. It invokes the project's `zig build extension` step and writes the extension directly into a platform wheel. Python 3.10+ is required.

## Use in another project

Build this backend with `uv build backend --out-dir dist/backend` from the parent repository. Give the consuming project access to that wheel with `uv build --find-links /path/to/dist/backend` or `uv sync --find-links /path/to/dist/backend`. The backend does not need to be published.

```toml
[build-system]
requires = ["zigbuild-python==0.1.0"]
build-backend = "zigbuild_python"

[tool.zigbuild]
module-name = "my_package._native"
python-source = "python"
optimize = "ReleaseFast"
cpu = "baseline"
sdist-include = ["docs/*.md", "tests/*.py"]
```

Alternatively, vendor the `zigbuild_python` directory under `backend/`. Set `backend-path = ["backend"]` and use the dependencies listed in this backend's `pyproject.toml` as the project's build requirements. This is how text-unidecodez builds from a fresh checkout or source archive.

## Project contract

- Declare static project metadata in `pyproject.toml` and place the import package in `python/my_package/`. Only the top-level package containing the extension goes into the wheel. Keep generated binaries out of the Python sources.
- Export the matching CPython initializer, for example `PyInit__native`. The Zig build step must install the leaf module name followed by the supplied extension suffix directly under `--prefix`.
- Accept `-Dpython`, `-Dextension-suffix`, `-Doptimize`, `-Dcpu` and `-Dtarget`. Native builds use the active interpreter's headers. Cross builds also receive `-Dpython-include` and, for Windows, `-Dpython-lib`.
- The source archive includes `pyproject.toml`, the Python package, `build.zig`, optional `build.zig.zon`, `src/`, the declared readme and licenses, and any vendored backend. Use `sdist-include` for additional project-relative file globs.

## Commands

```sh
uv sync
uv build
uv build --wheel --python 3.13 -Ctarget=aarch64-linux-gnu.2.28
uv build --wheel --python 3.13 -Ctarget=aarch64-macos.12.0
uv build --wheel --python 3.13 -Ctarget=x86_64-windows-gnu
```

`target`, `cpu`, `optimize` and `headers` can be set under `[tool.zigbuild]` or overridden with `-C`. Set `ZIG` to override the compiler executable. Native builds derive the ABI from the interpreter, including free-threaded CPython. Editable installs place the native extension beside the Python sources and add the source directory via a `.pth` file.

Supported cross targets are glibc Linux x86-64 and AArch64, macOS Intel and Apple Silicon, and Windows x86-64 GNU. Defaults are glibc 2.28 and macOS 12. Cross builds require standard CPython and use `uv python install` to cache a matching target distribution under `~/.cache/zigbuild-python`. Use `-Cheaders=/path/to/cache` to reuse a directory populated with `uv python install --install-dir`. The requested CPython patch release must be available for the target.

Platform tags describe the requested Zig baseline. For projects linking additional system libraries, check the wheel's actual portability separately with tools such as `uvx auditwheel show` on Linux.
