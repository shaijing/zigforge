# Release verification

The tag and manual [workflow](../.github/workflows/build.yml) tests the installed backend and starter project on Ubuntu, macOS and Windows. Each OS runs CPython 3.10 through 3.15 and free-threaded 3.13t through 3.15t. Stable ABI jobs install the same abi3 wheel across standard interpreters and the same dual wheel on 3.15 and 3.15t. The example also exercises error handling and integer boundaries.

The cross-build stage compiles all nine targets using standard CPython 3.13 on Linux. These imports run on the corresponding hosts after inspection.

| Wheel platform | Import environment |
| --- | --- |
| `manylinux_2_28_x86_64`, `manylinux_2_28_aarch64` | Ubuntu x64 and ARM64 |
| `musllinux_1_2_x86_64`, `musllinux_1_2_aarch64` | Alpine containers on x64 and ARM64 |
| `macosx_12_0_x86_64`, `macosx_12_0_arm64` | Intel and Apple Silicon macOS |
| `macosx_12_0_universal2` | Both macOS architectures, in separate environments from the thin wheels |
| `win_amd64`, `win_arm64` | Windows x64 and ARM64 |

These tests exercise representative operating systems and architectures. They do not certify every OS release, libc version or external library. A tag alone does not establish a passing run. Check the [workflow results](https://github.com/shaijing/zigforge/actions/workflows/build.yml) for the exact commit.

## Reproduce the checks

In a fresh copy of the repository, build the backend and generate a disposable extension project.

```sh
uv build
export UV_FIND_LINKS="$PWD/dist"
uv run zigforge init check-app
cd check-app
uvx --from "$UV_FIND_LINKS"/zigforge-1.0.0-py3-none-any.whl zigforge build -p 3.13 --target all -j 2
uvx --from "$UV_FIND_LINKS"/zigforge-1.0.0-py3-none-any.whl zigforge inspect dist/*.whl
```

On a matching host, copy `dist/` and run the following. Select an individual wheel with `--with ./dist/FILENAME.whl` to test universal2 separately.

```sh
uv run --no-project --isolated -p 3.13 --no-index --find-links dist --with check-app==0.1.0 python -I -W error -c 'import check_app; assert check_app.hello() == "Hello from Zig!"'
```
