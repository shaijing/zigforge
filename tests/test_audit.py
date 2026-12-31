"""Verify wheels without loading their contents or downloading native tools."""

import json
import shutil
import struct
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from wheel.wheelfile import WheelFile

from zigforge.audit import check_native, inspect_wheel, repair_wheel
from zigforge.cli import main


class AuditTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.wheel = self.create()

    def create(self, platform="manylinux_2_28_x86_64", tag=None, name="demo", binary=None):
        suffix = f"cp313-cp313-{platform}"
        path = self.root / f"demo-1.0-{suffix}.whl"
        with WheelFile(path, "w") as wheel:
            filename = "demo/_native.so"
            if platform.startswith("win"):
                filename = "demo/_native.pyd"
                default = b"MZ" + bytes(58) + struct.pack("<I4sH", 64, b"PE\0\0", 0x8664)
            elif platform.startswith("macosx"):
                default = struct.pack("<8I", 0xFEEDFACF, 0x0100000C, 0, 6, 0, 0, 0, 0)
            else:
                default = b"\x7fELF\x02\x01" + bytes(10) + struct.pack("<HH", 3, 62)
            wheel.writestr(filename, default if binary is None else binary)
            wheel.writestr(
                "demo-1.0.dist-info/WHEEL",
                f"Wheel-Version: 1.0\nRoot-Is-Purelib: false\nTag: {tag or suffix}\n",
            )
            wheel.writestr(
                "demo-1.0.dist-info/METADATA",
                f"Metadata-Version: 2.2\nName: {name}\nVersion: 1.0\n",
            )
        return path

    def test_offline_inspect(self):
        output = StringIO()
        with patch("subprocess.run") as run, redirect_stdout(output):
            self.assertEqual(main(["inspect", "--json", str(self.wheel)]), 0)
        run.assert_not_called()
        data = json.loads(output.getvalue())[0]
        self.assertEqual(data["name"], "demo")
        self.assertEqual(data["binaries"], ["demo/_native.so"])
        self.assertEqual(data["files"], 4)

    def test_rejects_mislabeled_binaries(self):
        for platform in (
            "macosx_12_0_universal2",
            "macosx_12_0_x86_64",
            "musllinux_1_2_aarch64",
            "manylinux_2_28_aarch64",
            "win_arm64",
        ):
            with self.subTest(platform=platform), self.assertRaises(ValueError):
                inspect_wheel(self.create(platform))
        for platform in (
            "manylinux_2_28_x86_64",
            "musllinux_1_2_x86_64",
            "macosx_12_0_arm64",
            "win_amd64",
        ):
            with self.subTest(platform=platform), self.assertRaises(ValueError):
                inspect_wheel(self.create(platform, binary=b"invalid"))

    def test_metadata_and_tags(self):
        with self.assertRaisesRegex(ValueError, "METADATA"):
            inspect_wheel(self.create(name="other"))
        with self.assertRaisesRegex(ValueError, "tags"):
            inspect_wheel(self.create(tag="py3-none-any"))

    def test_modified_file(self):
        with ZipFile(self.wheel) as wheel:
            files = {path: wheel.read(path) for path in wheel.namelist()}
        files["demo/_native.so"] = b"x" * len(files["demo/_native.so"])
        with ZipFile(self.wheel, "w") as wheel:
            for name, data in files.items():
                wheel.writestr(name, data)
        with self.assertRaisesRegex(ValueError, "Hash mismatch"):
            inspect_wheel(self.wheel)

    def test_unrecorded_file(self):
        with ZipFile(self.wheel, "a") as wheel:
            wheel.writestr("extra", b"x")
        with self.assertRaisesRegex(ValueError, "missing from RECORD"):
            inspect_wheel(self.wheel)

    def test_unsafe_filename(self):
        with ZipFile(self.wheel, "a") as wheel:
            wheel.writestr("../bad", b"x")
        with self.assertRaisesRegex(ValueError, "Unsafe wheel path"):
            inspect_wheel(self.wheel)

    def test_linux_check_enforces_policy(self):
        report = inspect_wheel(self.wheel)
        with patch("sys.platform", "linux"), patch("subprocess.check_output") as show:
            show.return_value = '{"overall_tag":"manylinux_2_17_x86_64"}'
            check_native(self.wheel, report)
            self.assertIn("--json", show.call_args.args[0])
            for result in (
                {"external_libs": {"libfoo.so": None}},
                {"overall_tag": "manylinux_2_34_x86_64"},
                {"overall_tag": "manylinux_2_17_aarch64"},
                {"overall_tag": "linux_x86_64"},
            ):
                show.return_value = json.dumps(result)
                with self.subTest(result=result), self.assertRaises(ValueError):
                    check_native(self.wheel, report)

    def test_repair_stages_and_rechecks(self):
        original = self.wheel.read_bytes()
        output = self.root / "fixed"

        def repair(command, **kwargs):
            self.assertTrue(kwargs["check"])
            directory = Path(command[command.index("-w") + 1])
            self.assertNotEqual(output, directory)
            self.assertIn("--no-update-tags", command)
            shutil.copy(self.wheel, directory)

        with (
            patch("sys.platform", "linux"),
            patch("subprocess.run", side_effect=repair),
            patch("zigforge.audit.check_native") as check,
        ):
            result = repair_wheel(self.wheel, output)
            self.assertTrue(result.exists())
            check.assert_called_once()
            result.write_bytes(b"previous")
            check.side_effect = ValueError("failed")
            with self.assertRaisesRegex(ValueError, "failed"):
                repair_wheel(self.wheel, output)
        self.assertEqual(result.read_bytes(), b"previous")
        self.assertEqual(self.wheel.read_bytes(), original)

    def test_platform_specific_tools(self):
        for host, platform, tool in (
            ("darwin", "macosx_12_0_arm64", "delocate-wheel"),
            ("win32", "win_amd64", "delvewheel"),
        ):
            path = self.create(platform)

            def run(command, **kwargs):
                shutil.copy(command[-1], command[command.index("-w") + 1])

            with patch("sys.platform", host), patch("subprocess.run", side_effect=run) as call:
                check_native(path, inspect_wheel(path))
                self.assertIn(tool, call.call_args.args[0])
                with self.assertRaisesRegex(ValueError, "target OS"):
                    check_native(self.wheel, inspect_wheel(self.wheel))
