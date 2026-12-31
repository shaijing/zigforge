# Wheel auditing and file selection

## Inspect an existing wheel

```sh
zigforge inspect dist/*.whl
zigforge inspect dist/*.whl --json
zigforge inspect dist/*.whl --audit check
```

The default inspection works offline on any host. It reads the archive without importing the extension. It checks paths, duplicate entries, `RECORD` coverage, sizes and hashes, distribution metadata and wheel tags. It checks ELF machine types on x86-64 and ARM64 Linux, PE machine types on Windows x64 and ARM64, and Mach-O CPU types on macOS, including both universal2 slices. JSON output is an array with the filename, distribution, version, tags, file count, uncompressed size in bytes and native library paths. A failed check exits with a nonzero status. These checks verify internal consistency. They do not authenticate the publisher.

## Check or repair native dependencies

```sh
zigforge build --audit check
zigforge build --audit repair
zigforge repair dist/*.whl -o wheelhouse
uv build --wheel -Caudit=check -Cstrip=true
```

| Mode | Behavior |
| --- | --- |
| `skip` | Default. Build without running an external tool. |
| `check` | Verify the archive and reject unmet native dependencies or an incompatible platform policy. |
| `repair` | Bundle eligible dependencies in a staging directory and check the result before publishing it. |

ZigForge invokes tools on demand with `uvx`. The first invocation may download them. Use the target operating system with the required libraries available. For cross-platform builds, run plain `inspect` on the build host and run native checks on the target OS.

- Linux uses [auditwheel](https://github.com/pypa/auditwheel) to compare the detected architecture and libc baseline with the claimed platform tags. Repair also requests `patchelf` through uv if it is absent from PATH.
- macOS uses [delocate](https://github.com/matthew-brett/delocate). Windows uses [delvewheel](https://github.com/adang1345/delvewheel). In check mode the tool operates on a disposable copy. Newly bundled binaries or changed tags fail the check.

Standalone repair writes to `wheelhouse/` by default and requires a different destination from the input. Build-time repair preserves the requested filename. If an audit or repair fails, the previous wheel is left in place. Confirm that the licenses of bundled libraries permit redistribution. Test the repaired wheel in a clean environment.

## Strip debug symbols

```toml
[tool.zigforge.release]
strip = true
audit = "check"

[tool.zigforge.develop]
strip = false
```

`--strip` and `--no-strip` override the profile for `build` and `develop`. Omitting the setting leaves Zig's default unchanged. Stripping happens at link time and applies to the extension, not any libraries subsequently bundled by a repair tool.

Automatic scripts and the ZigForge 0.5.0 helper accept `-Dstrip=true` and `-Dstrip=false`. For an older copied helper or a custom `build.zig`, add the following field to the extension's `b.createModule` options before enabling this setting.

```zig
.strip = b.option(bool, "strip", "Strip debug information and local symbols"),
```

## Choose distribution contents

```toml
[tool.zigforge]
module-name = "demo._native"
python-source = "src"
include = ["assets/**/*.json"]
exclude = ["**/*.tmp", "src/demo/private/**"]
wheel-include = ["src/extra_package/**"]
wheel-exclude = ["src/demo/testdata/**"]
sdist-include = ["tests/**", "docs/*.md"]
sdist-exclude = ["tests/output/**"]
```

Patterns are relative to the project root. Use `*` for a single path component and `**` for recursion. Use `directory/**` to include a directory tree. Absolute paths and parent traversal are rejected.

- The default wheel includes the top-level Python package and compiled extension. Include patterns add files. Files under `python-source` lose that prefix in the wheel. Other files keep their project-relative paths. Destination collisions fail the build.
- `include` and `exclude` apply to both distributions. The `wheel-` and `sdist-` keys narrow the scope. Exclusions win over inclusions. The sdist also carries `wheel-include` inputs so uv can build the wheel from it. Avoid excluding those inputs from the sdist.
- The generated extension and distribution metadata remain mandatory. The sdist retains its project metadata, declared readme and licenses, build script or automatic entry point and vendored backend. Keep all imported Zig sources and build dependencies available.
- File globs skip Python bytecode, stale `.so` and `.pyd` files, wheels, source archives, top-level `dist/` and `build/`, common caches, `.git/` and `.venv/`. Use narrow globs and review the archive before sharing.
- Editable installs expose the Python source tree directly. File filters control packaged distributions.
