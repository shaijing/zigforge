# Stable ABIs and the Limited API

ZigForge defaults to the CPython ABI of the build interpreter. Use a stable ABI when the extension and its dependencies can use the [Limited API](https://docs.python.org/3/c-api/stable.html).

| `abi` | Default floor | Wheel tags on Linux | Supported runtimes |
| --- | --- | --- | --- |
| `native` | Current interpreter | e.g. `cp313-cp313` | Matching CPython ABI |
| `abi3` | 3.10 | `cp310-abi3` | Standard CPython |
| `abi3t` | 3.15 | `cp315-abi3t` | Free-threaded CPython |
| `abi3.abi3t` | 3.15 | `cp315-abi3.abi3t` | Standard and free-threaded CPython |

## Build and test

```sh
uvx zigforge init hello --abi abi3.abi3t
cd hello
uv build --python 3.15
for version in 3.15 3.15t; do
    uv run --no-project --isolated -p "$version" --with dist/*.whl python -I -W error -c 'import hello; print(hello.hello())'
done
```

For an existing extension, set the ABI under `[tool.zigforge]` and keep `[project].requires-python` aligned with the versions you support.

```toml
[tool.zigforge]
module-name = "hello._native"
python-source = "src"
abi = "abi3"
minimum-python = "3.11"
```

```sh
uv build --wheel --python 3.15 -Cabi=abi3 -Cminimum-python=3.11
uvx zigforge build --abi abi3 --minimum-python 3.11 -p 3.11 3.15 --dry-run
```

The minimum controls the API macro and wheel tag. It must be a major and minor version such as `3.11`. Use a non-debug CPython at or above the floor. Build `abi3` with standard CPython. Cross-compiling also requires a standard interpreter. Use a free-threaded interpreter for `abi3t` editable installs. The `abi3t` starter pins it in `.python-version`. When switching editable ABIs, use `zigforge clean --dry-run` and `zigforge clean` to remove binaries that could take precedence during import.

## Custom extensions

The Zig helper passes `Py_LIMITED_API` to the C translator. For example, 3.10 maps to `0x030a0000`. The opaque ABI also sets `Py_TARGET_ABI3T` and uses the CPython 3.15 module export slots described in [PEP 803](https://peps.python.org/pep-0803/). The [starter extension](../src/zigforge/templates/main.zig) uses `PyInit__native` for classic initialization and `PyModExport__native` for opaque initialization. Review thread safety before declaring that an extension can run without the GIL.

If you maintain a local helper, update it to match the backend. Custom scripts must accept `-Dlimited-api=0x...` and, for opaque builds, `-Dabi3t=true`. Apply the macros before including Python.h. On Unix the suffix is `.abi3.so` or `.abi3t.so`. Windows uses `.pyd` and links `python3.lib` or `python3t.lib`. The dual wheel contains one opaque binary and declares two tags in WHEEL.

Zig declarations that bypass Python.h and linked libraries can still depend on version-specific symbols. Test the installed wheel on the oldest supported interpreter and on each runtime variant before publishing. Wheel metadata checks alone cannot establish binary compatibility.
