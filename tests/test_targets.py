"""Cross-target metadata, binary layout and compiler dispatch."""

import struct
import sys
import sysconfig
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from zigforge.compiler import _normalize_musl, compile_extension
from zigforge.config import Config, Options
from zigforge.targets import _host, parse_target, resolve
from zigforge.universal import combine, verify_universal


def macho(cpu, subtype):
    return struct.pack("<8I", 0xFEEDFACF, cpu, subtype, 6, 0, 0, 0, 0) + b"payload"


INTEL = macho(0x01000007, 3)
ARM = macho(0x0100000C, 0)


class PlatformTests(unittest.TestCase):
    def test_windows_arm_native(self):
        with (
            patch("sys.platform", "win32"),
            patch("sysconfig.get_platform", return_value="win-arm64"),
        ):
            self.assertEqual(_host(), "aarch64-windows-gnu")
            spec = parse_target("native")
            self.assertEqual(spec.wheel, "win_arm64")
            self.assertFalse(spec.cross)

    def test_musl_native(self):
        with patch("zigforge.targets._host", return_value="x86_64-linux-musl"):
            native = parse_target("native")
            self.assertFalse(native.cross)
            self.assertEqual(native.wheel, "musllinux_1_2_x86_64")
            self.assertTrue(parse_target("x86_64-linux-gnu").cross)

    def test_native_musl_requires_a_compatible_runtime(self):
        with (
            patch("sys.platform", "linux"),
            patch("sysconfig.get_config_var", return_value="aarch64-linux-musl"),
            patch("zigforge.targets.platform_tags") as tags,
        ):
            tags.return_value = ["linux_aarch64"]
            self.assertIsNone(_host())
            tags.return_value = ["musllinux_1_2_aarch64", "linux_aarch64"]
            self.assertEqual(_host(), "aarch64-linux-musl")

    def test_target_aliases(self):
        self.assertEqual(parse_target("universal2"), parse_target("universal2-macos.12.0"))
        self.assertEqual(parse_target("macos-universal2"), parse_target("universal2-apple-darwin"))
        self.assertEqual(parse_target("arm64-windows-gnu"), parse_target("aarch64-windows-gnu"))
        self.assertEqual(parse_target("x86_64-linux-musl.1.2"), parse_target("x86_64-linux-musl"))
        for bad in ("universal2-macos.10.0", "x86_64-linux-musl.1.1", "arm-windows-gnu"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_target(bad)

    def test_universal2_is_never_editable(self):
        config = Config(
            {
                "tool": {"zigforge": {"module-name": "demo._native"}},
                "build-system": {"build-backend": "zigforge"},
            }
        )
        with self.assertRaises(ValueError):
            config.options({"target": "universal2"}, editable=True)

    @unittest.skipIf(sysconfig.get_config_var("Py_GIL_DISABLED"), "standard ABI only")
    def test_target_header_caches(self):
        abi = f"{sys.version_info.major}{sys.version_info.minor}"
        with (
            TemporaryDirectory() as tmp,
            patch("zigforge.targets._host", return_value="x86_64-linux-gnu"),
            patch("platform.python_version", return_value="3.13.0"),
            patch("subprocess.run") as run,
        ):
            for arch in ("x86_64", "aarch64"):
                target = resolve(f"{arch}-linux-musl")
                self.assertTrue(target.tag.endswith(f"-musllinux_1_2_{arch}"))
                self.assertEqual(target.suffix, f".cpython-{abi}-{arch}-linux-musl.so")
                include = Path(
                    tmp,
                    f"cpython-3.13.0-linux-{arch}-musl/include/python3.{sys.version_info.minor}",
                )
                include.mkdir(parents=True)
                (include / "Python.h").touch()
                self.assertEqual(target.headers(Path(tmp)), [f"-Dpython-include={include}"])
            if sys.version_info >= (3, 11):
                target = resolve("aarch64-windows-gnu")
                self.assertTrue(target.tag.endswith("-win_arm64"))
                self.assertEqual(target.suffix, f".cp{abi}-win_arm64.pyd")
                root = Path(tmp, "cpython-3.13.0-windows-aarch64-none")
                (root / "include").mkdir(parents=True)
                (root / "include/Python.h").touch()
                (root / "libs").mkdir()
                library = root / "libs" / f"python{abi}.lib"
                library.touch()
                self.assertIn(f"-Dpython-lib={library}", target.headers(Path(tmp)))
            else:
                with self.assertRaisesRegex(ValueError, "3.11"):
                    resolve("aarch64-windows-gnu")
            run.assert_not_called()

    def test_musl_link_normalization(self):
        with TemporaryDirectory() as tmp, patch("subprocess.run") as run:
            binary = Path(tmp) / "demo.so"
            binary.write_bytes(b"already libc.musl-x86_64.so.1\0")
            _normalize_musl(binary, "x86_64")
            run.assert_not_called()
            binary.write_bytes(b"libc.so\0")

            def replace(command, check):
                self.assertTrue(check)
                self.assertIn("libc.musl-aarch64.so.1", command)
                Path(command[command.index("--output") + 1]).write_bytes(b"normalized")

            run.side_effect = replace
            _normalize_musl(binary, "aarch64")
            self.assertEqual(binary.read_bytes(), b"normalized")


class UniversalTests(unittest.TestCase):
    def test_round_trip(self):
        with TemporaryDirectory() as tmp:
            intel, arm, output = (Path(tmp, name) for name in ("intel", "arm", "output"))
            intel.write_bytes(INTEL)
            arm.write_bytes(ARM)
            combine(intel, arm, output)
            data = output.read_bytes()
            verify_universal(BytesIO(data), len(data))
            for i, original in enumerate((INTEL, ARM)):
                _, _, offset, size, align = struct.unpack_from(">5I", data, 8 + i * 20)
                self.assertEqual(offset % (1 << align), 0)
                self.assertEqual(data[offset : offset + size], original)
            with self.assertRaises(ValueError):
                combine(arm, intel, output)
            self.assertEqual(output.read_bytes(), data)
            for invalid in (ARM, data[:-1], data.replace(INTEL, ARM)):
                with self.assertRaises(ValueError):
                    verify_universal(BytesIO(invalid), len(invalid))

    @unittest.skipIf(sysconfig.get_config_var("Py_GIL_DISABLED"), "standard ABI only")
    def test_compiler_uses_distinct_prefixes_and_targets(self):
        target = resolve("universal2-macos.13.0")
        self.assertTrue(target.cross)
        self.assertTrue(target.tag.endswith("macosx_13_0_universal2"))
        project = SimpleNamespace(config=SimpleNamespace(zig_version=None), module=Path("pkg/core"))
        options = Options(target, "baseline", "ReleaseFast", Path("cache"), {}, None, "skip")

        def compile_slice(zig, project, options, prefix):
            binary = prefix / ("core" + options.target.suffix)
            binary.write_bytes(INTEL if options.target.zig.startswith("x86_64") else ARM)
            return binary

        with (
            TemporaryDirectory() as tmp,
            patch("zigforge.compiler.find_zig", return_value="zig"),
            patch("zigforge.compiler._compile", side_effect=compile_slice) as run,
        ):
            output = compile_extension(project, options, Path(tmp))
            self.assertEqual(output.name, "core" + target.suffix)
            self.assertEqual(
                [call.args[2].target.zig for call in run.call_args_list],
                ["x86_64-macos.13.0-none", "aarch64-macos.13.0-none"],
            )
            self.assertEqual(len({call.args[3] for call in run.call_args_list}), 2)
            with output.open("rb") as stream:
                verify_universal(stream, output.stat().st_size)
