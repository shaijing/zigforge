# Local development

Run these commands in the extension project's root. To work from a local ZigForge build, follow the [quick start](../README.md#quick-start) and replace `uvx zigforge` with the local wheel invocation.

## Watch and test

```sh
uvx zigforge watch -p 3.13
uvx zigforge build --watch --interval 0.25
uvx zigforge test --watch
uvx zigforge test -- python -m pytest -q
uvx zigforge test -- zig build test
```

`watch` is shorthand for `develop --watch`. It rebuilds the editable extension using `uv sync --inexact`. The watcher runs once immediately, then monitors the project configuration, build scripts, package, `src/`, `tests/` and files selected for the source archive. It waits for a quiet polling interval (default 0.5 seconds) after changes. A failed build or test leaves the watcher active for the next edit. Press Ctrl+C to stop.

`test` refreshes the editable install before running `python -m unittest discover -s tests` when `tests/test*.py` files exist. Otherwise it imports the extension in isolated mode. Supply a command after `--` to use a custom runner. ZigForge passes the arguments directly to `uv run --no-sync`. Include pytest in your development dependencies for the pytest example. The Zig example requires a project build script with a test step.

## Incremental builds

```sh
uv build --wheel -Cincremental=true
uvx zigforge build --incremental
uvx zigforge test --watch --no-incremental
uvx zigforge clean --cache --dry-run
```

Watch mode enables incremental builds by default. Other commands opt in through `--incremental` or `incremental = true` under `[tool.zigforge]`. For repeated local builds, use `uv build --wheel` to build directly from the source tree. Building through an unpacked sdist uses a fresh working directory.

ZigForge caches compiled extensions under `.zig-cache/zigforge/`. The key includes the contents and paths of source archive inputs, ZigForge and Zig versions, the Python installation, target, ABI and build settings. A hit skips compilation. Packaging and configured wheel audits still run. Use `sdist-include` for extra build inputs. External SDKs, system libraries and custom environment variables can change without affecting the key. Use `--no-incremental` for such builds or clear the local cache with `zigforge clean --cache`, which also removes the project's build artifacts.

## JSON diagnostics

```sh
uvx zigforge doctor --json
uvx zigforge check --json
uvx zigforge build --matrix --dry-run --json
uvx zigforge test --watch --json
```

Structured results go to stdout. Tool logs go to stderr. A result includes `command` and `ok`, plus details such as `checks`, `jobs`, `artifacts` or an error. Watch mode writes one JSON object per run. Successful `inspect --json` calls retain the array of wheel reports. Non-watch commands exit with a nonzero status on failure.
