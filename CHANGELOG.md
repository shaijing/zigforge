# Changelog

## 1.0.0

ZigForge builds CPython extensions with Zig and uv. This release defines the 1.x compatibility policy for the PEP 517 and PEP 660 hooks, command line, configuration, JSON reports and Zig helper.

- Build regular and editable wheels from a single Zig source or a custom build script.
- Select native, abi3, abi3t or dual ABI wheels. Build a Python and platform matrix with uv.
- Inspect ELF, Mach-O and PE architectures across nine targets, including universal2 and Windows ARM64.
- Run tests on changes, cache unchanged binaries and generate GitHub workflows for releases and trusted publishing.

The release includes a Python wheel, a source archive usable by the Zig package manager and SHA256SUMS. Use CPython 3.10 or newer and Zig 0.17.1 for the included examples.

See the [quick start](https://github.com/shaijing/zigforge/blob/v1.0.0/README.md), [compatibility policy](https://github.com/shaijing/zigforge/blob/v1.0.0/docs/api.md) and [working example](https://github.com/shaijing/zigforge/tree/v1.0.0/examples/digit-sum).

## 0.9.0 and earlier

The development series introduced the build backend, wheel matrices, auditing and repair, cross-compilation, stable ABIs, release automation and local development commands.
