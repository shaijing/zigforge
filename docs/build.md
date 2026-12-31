# Configure a Zig extension project

Add the following sections to the consuming project's `pyproject.toml`. Replace `my_package._native` with the dotted name of the extension.

```toml
[build-system]
requires = ["zigforge==0.1.0"]
build-backend = "zigforge"

[tool.zigforge]
module-name = "my_package._native"
python-source = "src"
optimize = "ReleaseFast"
cpu = "baseline"
sdist-include = ["docs/*.md", "tests/*.py"]
```

To use the local wheel, set `UV_FIND_LINKS` to its directory in the shell where you run the commands below.

```sh
export UV_FIND_LINKS=/path/to/zigforge/dist
```

Alternatively, copy `src/zigforge/` to `backend/zigforge/` in the consuming project. Set `backend-path = ["backend"]` under `[build-system]` and replace `requires` with the runtime dependencies from this backend's `[project].dependencies`.

## Project layout and build step

- Declare static project metadata in `pyproject.toml` and place the import package in `src/my_package/` for the example above. The default source directory is `python/` when `python-source` is omitted. Only the top-level package containing the extension goes into the wheel. Keep generated binaries out of the Python sources.
- Export the matching CPython initializer, for example `PyInit__native`. The Zig build step must install the leaf module name followed by the supplied extension suffix directly under `--prefix`.
- Accept `-Dpython`, `-Dextension-suffix`, `-Doptimize`, `-Dcpu` and `-Dtarget`. Native builds use the active interpreter's headers. Cross builds also receive `-Dpython-include` and, for Windows, `-Dpython-lib`.
- The source archive includes `pyproject.toml`, the Python package, `build.zig`, optional `build.zig.zon`, `src/`, the declared readme and licenses, and any vendored backend. Use `sdist-include` for additional project-relative file globs.

## Build the extension

The CLI uses the CPython interpreter running ZigForge. The following commands build a wheel, a source archive, both artifacts, and an editable install respectively.

```sh
zigforge build --optimize ReleaseSafe
zigforge build --sdist
zigforge build --wheel --sdist -o artifacts
zigforge develop --python 3.13
```

Use `--target`, `--cpu`, `--optimize` and `--headers` to override wheel settings. Optimization modes are `Debug`, `ReleaseFast` (default), `ReleaseSafe` and `ReleaseSmall`. The editable command runs `uv sync --inexact` and requests a native rebuild of the current package. It accepts `--cpu` and `--optimize`.

## Build with uv

Run these commands from the consuming project's root with Zig on your `PATH`.

```sh
uv sync
uv build
uv build --wheel --python 3.13 -Ctarget=aarch64-linux-gnu.2.28
uv build --wheel --python 3.13 -Ctarget=aarch64-macos.12.0
uv build --wheel --python 3.13 -Ctarget=x86_64-windows-gnu
```

`target`, `cpu`, `optimize` and `headers` can be set under `[tool.zigforge]` or overridden with `-C`. Set `ZIG` to override the compiler executable. Native builds derive the ABI from the interpreter, including free-threaded CPython. Editable installs place the native extension beside the Python sources and add the source directory via a `.pth` file.

Supported cross targets are glibc Linux x86-64 and AArch64, macOS Intel and Apple Silicon, and Windows x86-64 GNU. Defaults are glibc 2.28 and macOS 12. Cross builds require standard CPython and use `uv python install` to cache a matching target distribution under `~/.cache/zigforge`. Use `-Cheaders=/path/to/cache` to reuse a directory populated with `uv python install --install-dir`. The requested CPython patch release must be available for the target.

Platform tags describe the requested Zig baseline. For projects linking additional system libraries, check the wheel's actual portability separately with tools such as `uvx auditwheel show` on Linux.

## Generated projects

`zigforge init my-app` creates `src/my_app/__init__.py`, `src/main.zig`, `build.zig`, `pyproject.toml` and a Git ignore file. Use `--name` to override the distribution name. The destination must be empty or absent.

The starter function returns a new Python string on every call and shares no mutable state. On free-threaded CPython the template declares that the module can run without the GIL. Review this declaration before adding methods that share state.
