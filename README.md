# ZigForge

Build a CPython extension in Zig and distribute it as a Python wheel. ZigForge provides a CLI and a PEP 517 / PEP 660 build backend for projects with one native extension.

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

## CLI

| Command | Result |
| --- | --- |
| `zigforge init my-app` | Create a project with Python and Zig sources under `src/` |
| `zigforge build` | Build a wheel for the current CPython |
| `zigforge build --wheel --sdist` | Build both distributions |
| `zigforge build --target aarch64-linux-gnu.2.28` | Cross-compile a Linux ARM64 wheel |
| `zigforge develop` | Rebuild and install the extension in the project's uv environment |

Use `uvx --from "$UV_FIND_LINKS"/zigforge-0.1.0-py3-none-any.whl zigforge` in place of `zigforge` to run the local wheel without installing the tool globally.

See the [build guide](docs/build.md) for existing projects, target settings, the Zig build step and editable installs.

## Development

```sh
uv sync --locked
uv run ruff check
uv run ruff format --check
uv run python -I -m unittest discover -s tests
uv build
```

The backend is pure Python. Building the generated extension requires Zig.
