"""Exercise the Limited API policy independently of the host interpreter."""

import os
import sysconfig
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from packaging.version import Version

from zigforge import build_editable, build_wheel, prepare_metadata_for_build_wheel
from zigforge.abi import ABI
from zigforge.interpreter import Interpreter
from zigforge.matrix import plan
from zigforge.project import Project
from zigforge.scaffold import init
from zigforge.targets import Target


class StableTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(directory.name)
        init(Path(), "demo")

    def test_invalid_floors_and_policies(self):
        for abi, minimum in (
            ("native", "3.10"),
            ("abi3t", "3.14"),
            ("abi3", "3.9"),
            ("abi3", "3.11.2"),
            ("abi3.abi3t", 15),
            ("bad", None),
        ):
            with self.subTest(abi=abi, minimum=minimum), self.assertRaises(ValueError):
                ABI.parse(abi, minimum)
        self.assertFalse(ABI.parse("abi3").supports(15, True))
        self.assertTrue(ABI.parse("abi3t").supports(15, True))
        self.assertEqual(ABI.parse("abi3").macro, "0x030a0000")
        self.assertEqual(ABI.parse("abi3t").suffix("win_arm64"), ".pyd")

    def test_stable_wheel_and_prepared_metadata(self):
        for name in ("abi3", "abi3t", "abi3.abi3t"):
            with self.subTest(name=name):
                abi = ABI.parse(name)
                platform = "manylinux_2_28_x86_64"
                target = Target("native", abi.tag(platform), abi.suffix(platform), abi=abi)

                def compile_zig(command, abi=abi, target=target, **kwargs):
                    self.assertIn(f"-Dlimited-api={abi.macro}", command)
                    self.assertEqual("-Dabi3t=true" in command, abi.threaded)
                    directory = Path(command[command.index("--prefix") + 1])
                    (directory / ("_native" + target.suffix)).write_bytes(b"binary")

                with (
                    patch("zigforge.config.resolve", return_value=target),
                    patch("zigforge.compiler.find_zig", return_value="zig"),
                    patch("subprocess.run", side_effect=compile_zig),
                ):
                    info = Path("metadata") / prepare_metadata_for_build_wheel(
                        "metadata", {"abi": name}
                    )
                    filename = build_wheel("dist", {"abi": name}, info)
                    self.assertIn(target.tag, filename)
                    with ZipFile(Path("dist") / filename) as wheel:
                        self.assertIn(f"demo/_native{target.suffix}", wheel.namelist())
                        headers = wheel.read(info.name + "/WHEEL").decode()
                        for tag in name.split("."):
                            self.assertIn(f"Tag: cp3{abi.minimum}-{tag}-{platform}\n", headers)
                    (info / "WHEEL").write_text("Tag: cp310-cp310-win_amd64\n")
                    with self.assertRaisesRegex(ValueError, "metadata"):
                        build_wheel("dist", {"abi": name}, info)

    @unittest.skipIf(sysconfig.get_config_var("Py_GIL_DISABLED"), "abi3 requires a GIL build")
    def test_editable_rejects_shadowed_binary(self):
        existing = Path("src/demo/_native" + sysconfig.get_config_var("EXT_SUFFIX"))
        existing.touch()
        with self.assertRaisesRegex(ValueError, "shadow"):
            build_editable("dist", {"abi": "abi3"})
        self.assertTrue(existing.exists())

    def test_matrix_deduplicates_per_target(self):
        interpreters = [
            Interpreter("3.10", Version("3.10.13"), False),
            Interpreter("3.13", Version("3.13.2"), False),
            Interpreter("3.15t", Version("3.15.1"), True),
        ]
        with patch("zigforge.matrix.discover", return_value=interpreters):
            jobs = plan(
                Project(),
                requests=None,
                targets=["x86_64-linux-gnu", "aarch64-macos"],
                dry_run=True,
                find=True,
                policy=ABI.parse("abi3"),
            )
            self.assertEqual(len(jobs), 2)
            self.assertEqual({job.python.label for job in jobs}, {"3.10"})
            jobs = plan(
                Project(),
                requests=None,
                targets=["native"],
                dry_run=True,
                find=True,
                policy=ABI.parse("abi3.abi3t"),
            )
            self.assertEqual([job.python.label for job in jobs], ["3.15t"])

    def test_incompatible_explicit_build(self):
        python = Interpreter("3.13t", Version("3.13.2"), True)
        with (
            patch("zigforge.matrix.select", return_value=python),
            self.assertRaisesRegex(ValueError, "incompatible"),
        ):
            plan(
                Project(),
                requests=["3.13t"],
                targets=None,
                dry_run=True,
                find=False,
                policy=ABI.parse("abi3"),
            )

    def test_override_resets_inherited_floor(self):
        path = Path("pyproject.toml")
        path.write_text(
            path.read_text().replace(
                "[tool.zigforge]", '[tool.zigforge]\nabi="abi3"\nminimum-python="3.12"'
            )
        )
        config = Project().config
        self.assertEqual(config.policy({}).minimum, 12)
        self.assertEqual(config.policy({"minimum-python": ["3.11"]}).minimum, 11)
        self.assertEqual(config.policy({"abi": "native"}), ABI())
        self.assertEqual(config.policy({"abi": "abi3t"}).minimum, 15)
