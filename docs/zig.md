# Zig build scripts

ZigForge 1.0.0 supports automatic builds, an editable local script and a Zig package dependency. Each uses the same helper for the CPython headers, `translate-c`, ABI suffix, free-threaded builds, macOS linker settings and Windows import library.

## Automatic builds

Run `zigforge init my-app` and enter the new directory. The starter project pins Zig and ZON files to LF line endings so that `zig fmt --check` also works on Windows.

```text
my-app/
├── .gitattributes
├── .gitignore
├── pyproject.toml
└── src/
    ├── main.zig
    └── my_app/
        └── __init__.py
```

`uv sync` builds the editable extension. `uv build` builds the sdist and wheel. For local development, make the backend wheel available as described in the [quick start](../README.md#quick-start).

ZigForge selects a build script in this order.

1. If `build-file` is set, that script must exist.
2. Otherwise, a project-level `build.zig` takes precedence.
3. Otherwise, ZigForge creates a private script and helper in each build's staging directory. They are removed on success or failure. The source archive contains the input files so a new build can regenerate the script.

For example, this configuration uses a different entry point and module name.

```toml
[tool.zigforge]
module-name = "my_app._fast"
python-source = "src"
root-source-file = "native/extension.zig"
build-step = "extension"
```

The default entry point is `src/main.zig`. Paths are relative to the project root. The Zig file must export the matching initializer, here `PyInit__fast`. Use `@import("py")` for the translated Python C API and `py.module_head` for a classic module definition. For the opaque ABI, export `PyModExport__fast` and use module slots as shown in the [stable ABI guide](stable-abi.md). Include extra source files outside `src/` with `sdist-include`.

## Export the script

Run `zigforge generate-build` to create `build.zig` and `zigforge.zig`. For a new project, use `zigforge init my-app --build-zig`. Neither command replaces existing files. Keep both files under version control. Once exported, the script owns its source path, module name and step name. Keep these in sync when changing the project configuration.

```zig
const std = @import("std");
const zigforge = @import("zigforge.zig");

pub fn build(b: *std.Build) void {
    const ext = zigforge.addExtension(b, .{
        .name = "_native",
        .root_source_file = b.path("src/main.zig"),
    });
    zigforge.installExtension(b, ext);
}
```

For an existing script, run `zigforge generate-build --helper-only` beside it and import the copied file. The copied helper is a snapshot. Upgrading the Python package leaves the local file unchanged.

Use a project script for extra Zig modules, native libraries, package dependencies, custom `zig-options` or test steps. The helper accepts `.target` and `.optimize` when your script has already parsed the standard options. Pass `.extra_header` to append C declarations after `Python.h`. Use `.step_name` to match a custom `build-step`.

```zig
const target = b.standardTargetOptions(.{});
const optimize = b.standardOptimizeOption(.{});
const ext = zigforge.addExtension(b, .{
    .root_source_file = b.path("src/main.zig"),
    .target = target,
    .optimize = optimize,
    .extra_header = "enum { api_level = PY_MINOR_VERSION };",
});
ext.lib.root_module.addImport("core", b.createModule(.{
    .root_source_file = b.path("src/core.zig"),
    .target = target,
    .optimize = optimize,
}));
zigforge.installExtension(b, ext);
```

The result exposes `ext.lib`, `ext.filename`, `ext.python` and `ext.step_name`. Run `uv run zig build extension` for a native build in `zig-out/`. Use the [Python build commands](build.md#build-with-uv) for cross-compilation so ZigForge supplies the target Python headers, suffix and import library.

## Use the Zig package manager

The ZigForge source archive is also a Zig package. For a local test, run the following in a Zig project with a `build.zig.zon` manifest.

```sh
zig fetch --save=zigforge /absolute/path/to/zigforge/dist/zigforge-1.0.0.tar.gz
```

Use `const zigforge = @import("zigforge");` in `build.zig` instead of importing a local file. The API is the same. For distribution, fetch a pinned archive URL reachable from the build environment and commit its URL and hash in `build.zig.zon`. A local archive path only works on machines where that file exists. The Python build backend is still declared in `pyproject.toml`.
