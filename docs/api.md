# ZigForge 1.x compatibility policy

The public Python interface is the set of names exported by `zigforge.__all__`. Call build hooks from the extension project's root, normally through uv. The package's internal submodules may change between releases.

| Hook | Arguments in order | Return value |
| --- | --- | --- |
| `build_sdist` | `sdist_directory, config_settings=None` | Archive filename |
| `build_wheel`, `build_editable` | `wheel_directory, config_settings=None, metadata_directory=None` | Wheel filename |
| `prepare_metadata_for_build_wheel`, `prepare_metadata_for_build_editable` | `metadata_directory, config_settings=None` | Name of the created `.dist-info` directory |
| `get_requires_for_build_sdist`, `get_requires_for_build_wheel`, `get_requires_for_build_editable` | `config_settings=None` | Additional Python requirements, currently an empty list |

`zigforge.__version__` is the installed distribution version. Build dependencies are declared in `pyproject.toml`. Zig is an external compiler. Pass the prepared `.dist-info` directory itself when supplying metadata to a wheel build. Use the same settings for both calls.

## Compatibility within 1.x

- Existing hook names, positional arguments, keyword names and result types remain supported. Backward-compatible additions can appear in minor releases. Breaking changes require a new major release. Deprecated interfaces will be identified in the changelog before removal.
- Documented CLI commands, long options and [configuration keys](build.md) are public. Scripts should use full option names and JSON reports. Help text, log messages and progress output can change.
- `zigforge.addExtension`, `zigforge.installExtension`, `Options` and `Extension` in the [Zig helper](zig.md) are public for the documented Zig toolchain. A copied helper stays at the version you exported. Keep the helper, compiler and build dependency pinned for reproducible releases.
- Artifact checks may reject malformed or mislabeled files previously accepted. Platform support depends on matching CPython headers and toolchain availability. See the [platform matrix](platforms.md).

## Machine-readable commands

Use `--json` to send a single result to stdout, or one result per iteration in watch mode. Each object contains integer `schema_version` (currently 1) and boolean `ok`. Parsed commands identify themselves with `command`. Invalid command lines can fail before the command is known. Ignore unfamiliar fields.

```json
{"schema_version":1,"command":"build","ok":true,"dry_run":true,"abi":"native","jobs":[{"python":"3.13","target":"native"}],"artifacts":[]}
```

Successful `inspect --json` retains its array of [wheel reports](wheels.md). The `python` subcommand forwards arguments to uv. Use `zigforge --json python find 3.13` to wrap the output. Exit codes are 0 for success, 1 for command failure and 2 for argument parsing errors. A delegated uv command can return its own status. Failed probes appear individually in `doctor` reports.

## Upgrade from 0.9

Update the build requirement to `zigforge==1.0.0`. The existing CLI and configuration remain valid. JSON object results now include `schema_version`. The stricter inspector checks the architecture of single-platform macOS, Windows x64 and manylinux extensions. Rebuild a mismatched binary for the intended target before distributing it.
