# Configure a Zig extension project

Add the following sections to the consuming project's `pyproject.toml`. Replace `my_package._native` with the dotted name of the extension.

```toml
[build-system]
requires = ["zigforge==1.0.0"]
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

For a single extension, put the Zig entry point in `src/main.zig` or set `root-source-file` under `[tool.zigforge]`. The backend generates a temporary build script unless it finds a project build script. See the [Zig helper guide](zig.md) for the selection rules and custom builds.

- Declare static project metadata in `pyproject.toml` and place the import package in `src/my_package/` for the example above. The default source directory is `python/` when `python-source` is omitted. Only the top-level package containing the extension goes into the wheel. Keep generated binaries out of the Python sources.
- Export the matching CPython initializer, for example `PyInit__native`. A custom Zig build step must install the leaf module name followed by the supplied extension suffix directly under `--prefix`.
- Custom scripts must accept `-Dpython`, `-Dextension-suffix`, `-Doptimize`, `-Dcpu` and `-Dtarget`. Native builds use the active interpreter's headers. Cross builds also receive `-Dpython-include` and, for Windows, `-Dpython-lib`.
- The source archive includes `pyproject.toml`, the Python package, `src/`, the configured entry point or build script, any adjacent `zigforge.zig` and `.zon` manifest, the declared readme and licenses, and any vendored backend. Use `sdist-include` for additional project-relative file globs.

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
uv build --wheel --python 3.13 -Ctarget=aarch64-linux-musl
uv build --wheel --python 3.13 -Ctarget=universal2-macos.12.0
uv build --wheel --python 3.13 -Ctarget=aarch64-windows-gnu
```

`target`, `cpu`, `optimize` and `headers` can be set under `[tool.zigforge]` or overridden with `-C`. Set `ZIG` to override the compiler executable. The default ABI follows the interpreter, including free-threaded CPython. See [stable ABIs](stable-abi.md) for `abi` and `minimum-python` overrides. Use [incremental builds](development.md#incremental-builds) for repeated local builds. Editable installs place the native extension beside the Python sources and add the source directory via a `.pth` file.

## Supported targets

Use these values with `zigforge build --target`, `uv build --wheel -Ctarget=...` or the `targets` array in a [build matrix](#build-matrices).

| Target | Default wheel platform |
| --- | --- |
| `x86_64-linux-gnu` | `manylinux_2_28_x86_64` |
| `aarch64-linux-gnu` | `manylinux_2_28_aarch64` |
| `x86_64-linux-musl` | `musllinux_1_2_x86_64` |
| `aarch64-linux-musl` | `musllinux_1_2_aarch64` |
| `x86_64-macos` | `macosx_12_0_x86_64` |
| `aarch64-macos` | `macosx_12_0_arm64` |
| `universal2-macos` | `macosx_12_0_universal2` |
| `x86_64-windows-gnu` | `win_amd64` |
| `aarch64-windows-gnu` | `win_arm64` |

**Linux.** GNU targets accept a glibc baseline such as `.2.28`. The musl targets also accept the explicit suffix `.1.2`. They use musl-specific CPython headers and extension suffixes. For a generic `libc.so` dependency, ZigForge uses `patchelf` from PATH or `uvx patchelf` to select the architecture-specific musl library. Install [musllinux wheels](https://peps.python.org/pep-0656/) with a dynamically linked musl interpreter, for example on Alpine.

**macOS.** `universal2-macos` compiles the extension twice, once per architecture, and combines the slices in a single [universal binary](https://developer.apple.com/documentation/apple-silicon/building-a-universal-macos-binary). This works on Linux without Xcode or lipo. Both slices use the same deployment target. Select another baseline with `universal2-macos.13.0` (minimum 11.0). Aliases include `universal2`, `macos-universal2` and `universal2-apple-darwin`. Use `cpu = "baseline"` and provide dependencies for both architectures. Universal builds require a wheel, even on macOS.

**Windows.** ARM64 builds use the target interpreter's `pythonXY.lib` and `.cpXY-win_arm64.pyd` suffix. ZigForge supports this target from CPython 3.11. The alias `arm64-windows-gnu` is also accepted.

Cross builds require standard CPython and use `uv python install` to cache a matching target distribution under `~/.cache/zigforge`. Use `-Cheaders=/path/to/cache` to reuse a directory populated with `uv python install --install-dir`. The requested CPython patch release must be available for the target. Free-threaded interpreters and editable installs require native targets.

Platform tags describe the requested Zig baseline. See [wheel auditing and file selection](wheels.md) to check compatibility, bundle shared libraries, strip symbols and control distribution contents.

## Generated projects

`zigforge init my-app` creates `src/my_app/__init__.py`, `src/main.zig`, `pyproject.toml`, `.gitignore` and `.gitattributes`. Pass `--build-zig` to include `build.zig` and `zigforge.zig`. Use `--name` to override the distribution name. The destination must be empty or absent.

The starter function returns a new Python string on every call and shares no mutable state. On free-threaded CPython the template declares that the module can run without the GIL. Review this declaration before adding methods that share state.

## Build profiles

Set `strip` in either profile. Set `audit` in the release profile or the base table. Editable builds skip native dependency auditing.

The backend reads the release profile for wheels and the develop profile for editable installs. CLI flags and PEP 517 config settings take precedence over a profile. A profile overrides the base settings. Unspecified settings default to `ReleaseFast` and `baseline`.

```toml
[tool.zigforge]
module-name = "my_app._native"
python-source = "src"
# Set build-file only if you supply the script.
# build-file = "build.zig"
build-step = "extension"
zig-version = "0.17.1"

[tool.zigforge.release]
optimize = "ReleaseSmall"

[tool.zigforge.develop]
optimize = "Debug"
cpu = "native"
```

The optional `zig-version` must match the output of `zig version` exactly. A custom `build-file` is relative to the project root. The source archive includes that file and its adjacent `.zon` manifest. Add any extra sources outside `src/` and the Python package with `sdist-include`.

If the build script defines additional Zig options, pass them as strings, booleans or integers. The following example requires a build script that accepts `simd` and `threads`.

```toml
[tool.zigforge.zig-options]
simd = true
threads = 4

[tool.zigforge.develop.zig-options]
threads = 1
```

Each option becomes one Zig argument such as `-Dsimd=true`. Options merge by key. ZigForge reserves the target, CPU, optimization, strip, Python, library, include, extension suffix, `limited-api` and `abi3t` arguments.

## Build matrices

Use uv for Python management. These commands forward the supplied arguments to `uv python`.

```sh
zigforge python list --only-installed
zigforge python find 3.13
zigforge python install 3.12 3.13
```

Select interpreters by uv version request or executable path. A free-threaded version uses the `t` suffix. Use `--find-interpreters` to select installed interpreters automatically.

```sh
zigforge build --find-interpreters --dry-run
zigforge build -p 3.13 3.13t --target native -j 2
zigforge build --python 3.12 3.13 --target x86_64-linux-gnu aarch64-linux-gnu -j 2
zigforge build -p 3.13 --target all --headers ~/.cache/zigforge
```

For a repeatable build, save the matrix in the extension project's `pyproject.toml`.

```toml
[tool.zigforge.matrix]
python = ["3.12", "3.13"]
targets = ["x86_64-linux-gnu.2.28", "aarch64-linux-gnu.2.28"]
jobs = 2
```

```sh
zigforge build --matrix --dry-run
zigforge build --matrix --wheel --sdist -o artifacts
zigforge build --matrix --target native --jobs 1
```

- The matrix table applies only with `--matrix`. CLI values replace the corresponding dimension or worker limit. The defaults are the current interpreter, the configured target (otherwise `native`) and one worker.
- `all` selects all nine [supported targets](#supported-targets). Python 3.10 skips Windows ARM64. An explicit request for that unsupported pair fails. Equivalent platform tags are deduplicated.
- Discovery asks `uv python list` for installed CPython versions, filters by `requires-python` and Python 3.10+, and chooses the newest patch with development headers per ABI. It skips free-threaded cross builds. Requesting one explicitly is an error.
- Explicit interpreter requests use `uv run` for resolution. uv may download missing interpreters according to its own settings. A dry run disables those downloads and requires the requested interpreters to be installed. Two explicit patch versions that would write the same native ABI wheel are rejected. Stable ABI builds combine compatible requests into a single job per platform.
- Each matrix job runs `uv build --wheel --python ...` in its own build environment, using the project's declared backend. Make ZigForge 1.0.0 available through the build requirements or set `UV_FIND_LINKS` to the local wheel directory. The CLI's installed version cannot override an older backend pinned in the project.
- `--jobs` bounds concurrent uv builds. Zig controls compilation within each build. Results are staged separately and copied into the output directory only after every wheel build succeeds. A requested sdist is created once before the wheel builds.
- Single-interpreter builds without matrix options use the current ZigForge process. The PEP 517 hooks always build one distribution per invocation.

## Diagnostics and cleanup

Run these commands at the root of the extension project.

```sh
zigforge check
zigforge doctor
zigforge clean --dry-run
zigforge clean -o artifacts
zigforge clean --cache
```

`check` validates the project configuration, metadata and source files without running Zig or installing interpreters. `doctor` also reports the active interpreter, wheel tag, Zig version, uv and host Python headers. Failures return a nonzero exit code.

`clean` removes wheels and source archives for this distribution across all versions in the selected directory (default `dist/`), plus ABI-tagged editable binaries for the configured module. Preview with `--dry-run`. Cleanup is limited to the project tree. Only `--cache` removes the project-local `.zig-cache`. The virtual environment and global uv and Zig caches are retained.
