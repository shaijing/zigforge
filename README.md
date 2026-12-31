# ZigForge

Build a CPython extension from `src/main.zig` and distribute it as a Python wheel. ZigForge generates the build script automatically when the project has no `build.zig`. ZigForge provides a CLI and a PEP 517 / PEP 660 build backend for projects with one native extension.

## Quick start

Use CPython 3.10+, uv and Zig. The starter project is tested with Zig 0.17.1. From this repository, build the local backend and make its wheel available to uv.

```sh
uv build
export UV_FIND_LINKS="$PWD/dist"
uv run zigforge init demo-app
cd demo-app
uv sync
uv run python -c "import demo_app; print(demo_app.hello())"
uv build
```

The example prints `Hello from Zig!`. The last command builds the extension wheel and source archive in `demo-app/dist/`.

To use the [1.0.0 release](https://github.com/shaijing/zigforge/releases/tag/v1.0.0), download its wheel to an empty directory and set `UV_FIND_LINKS` to that directory's absolute path. Run `uvx --from "$UV_FIND_LINKS"/zigforge-1.0.0-py3-none-any.whl zigforge init demo-app` and continue with `cd demo-app` above. Keep the variable set for isolated builds.

Try the [digit sum example](examples/digit-sum/) to see how the Limited API handles Python integers, overflow and type errors.

## CLI

| Command | Result |
| --- | --- |
| `zigforge init my-app` | Create a project with Python and Zig sources under `src/` |
| `zigforge init my-app --build-zig` | Start with a customizable build script and local helper |
| `zigforge generate-build` | Export the script and helper for an existing project |
| `zigforge build` | Build a wheel for the current CPython |
| `zigforge check` | Check configuration, metadata and source files without compiling |
| `zigforge doctor` | Diagnose the project, Zig, uv and CPython headers |
| `zigforge build --python 3.12 3.13 -j 2` | Build two wheels in parallel with uv |
| `zigforge build --find-interpreters --dry-run` | Preview compatible installed interpreters |
| `zigforge build --matrix` | Build the Python and target combinations from `pyproject.toml` |
| `zigforge build --strip --audit check` | Strip debug symbols and check native dependencies |
| `zigforge inspect dist/*.whl --json` | Validate wheel contents and show a JSON report |
| `zigforge repair dist/*.whl` | Write verified repaired wheels to `wheelhouse/` |
| `zigforge build --wheel --sdist` | Build both distributions |
| `zigforge build --target aarch64-linux-gnu.2.28` | Cross-compile a Linux ARM64 wheel |
| `zigforge build --target x86_64-linux-musl` | Build for musllinux 1.2 |
| `zigforge build --target universal2-macos` | Combine Intel and Apple Silicon into one macOS wheel |
| `zigforge build --target aarch64-windows-gnu` | Build for Windows ARM64 with CPython 3.11+ |
| `zigforge develop` | Rebuild and install the extension in the project's uv environment |
| `zigforge test --watch` | Run tests on each edit, reusing unchanged builds |
| `zigforge watch` | Refresh the editable install when sources change |
| `zigforge build --abi abi3 --minimum-python 3.10` | Build a Limited API wheel |
| `zigforge init my-app --abi abi3.abi3t` | Target standard and free-threaded CPython 3.15+ |
| `zigforge generate-ci --release --pypi` | Write a GitHub workflow with opt-in publishing jobs |
| `zigforge publish --dry-run` | Check local distributions with uv before publishing |
| `zigforge clean --dry-run` | Preview project artifacts eligible for cleanup |

## Guides

- [Public API and 1.x compatibility](docs/api.md)
- [Platform verification](docs/platforms.md) and [release notes](CHANGELOG.md)
- [Targets, build profiles and matrices](docs/build.md)
- [Watch mode, incremental builds, tests and JSON](docs/development.md)
- [Stable ABIs and the Limited API](docs/stable-abi.md)
- [GitHub Actions, GitHub Releases and PyPI](docs/releases.md)
- [Wheel auditing and file selection](docs/wheels.md)
- [Custom Zig build scripts](docs/zig.md)

## Development

```sh
uv sync --locked
uv run ruff check
uv run ruff format --check
zig fmt --check build.zig build.zig.zon src/zigforge/zig src/zigforge/templates examples
uv run python -I -m unittest discover -s tests
uv build
```

The backend is pure Python. Building the generated extension requires Zig.
