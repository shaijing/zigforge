# A Limited API extension

This example exposes a Zig function that sums the decimal digits of an unsigned 64-bit integer. The Python binding checks the error indicator so that the valid input `2**64 - 1` is distinguishable from conversion failure.

Run from the repository root with Zig 0.17.1, CPython and uv. The example uses the local backend wheel.

```sh
uv build
export UV_FIND_LINKS="$PWD/dist"
cd examples/digit-sum
zig test src/core.zig
uv sync --python 3.13
uv run --no-sync python -c 'from digit_sum import digit_sum; print(digit_sum(2026))'
uv run --no-sync python -I -m unittest discover -s tests
uv build --python 3.10
for version in 3.10 3.15; do
    uv run --no-project --isolated -p "$version" --with dist/*.whl python -I -W error -m unittest discover -s tests
done
```

The function returns `10` for `2026`. Negative and oversized integers raise `OverflowError`. Passing a string raises `TypeError`. The example targets standard CPython. For a free-threaded module, start with `zigforge init my-app --abi abi3.abi3t` and follow the [stable ABI guide](../../docs/stable-abi.md).
