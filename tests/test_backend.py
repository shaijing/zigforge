"""Test the installed backend against a separate minimal project."""

import os
import sys
import sysconfig
import tarfile
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

import zigforge as backend
from zigforge.targets import resolve


class TargetTests(unittest.TestCase):
    def test_native_abi(self):
        target = resolve()
        self.assertEqual(target.suffix, sysconfig.get_config_var("EXT_SUFFIX"))
        self.assertEqual(target.headers(Path("unused")), [])
        abi = f"cp{sys.version_info.major}{sys.version_info.minor}"
        self.assertTrue(target.tag.startswith(f"{abi}-{abi}"))

    def test_unknown_target(self):
        for target in ("linux", "x86_64-linux-gnu.2.10", "x86_64-windows-msvc"):
            with self.assertRaises(ValueError):
                resolve(target)

    @unittest.skipIf(sysconfig.get_config_var("Py_GIL_DISABLED"), "standard ABI only")
    def test_cross_targets(self):
        with patch("zigforge.targets._host", return_value="x86_64-linux-gnu"):
            for spec, platform, suffix in (
                ("aarch64-linux-gnu.2.28", "manylinux_2_28_aarch64", "-aarch64-linux-gnu.so"),
                ("aarch64-macos.12.0", "macosx_12_0_arm64", "-darwin.so"),
                ("x86_64-macos.13.0-none", "macosx_13_0_x86_64", "-darwin.so"),
                ("x86_64-windows-gnu", "win_amd64", "-win_amd64.pyd"),
            ):
                with self.subTest(spec=spec):
                    target = resolve(spec)
                    self.assertTrue(target.tag.endswith("-" + platform))
                    self.assertTrue(target.suffix.endswith(suffix))
                    self.assertIsNotNone(target.distribution)


class BackendTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(temp.name)
        Path("pyproject.toml").write_text(
            """
[project]
name = "demo-module"
version = "1.2.3"
license-files = ["LICENSE"]
[project.scripts]
demo = "demo.cli:main"
[build-system]
requires = []
build-backend = "zigforge"
backend-path = ["backend"]
[tool.zigforge]
module-name = "demo._fast"
python-source = "lib"
sdist-include = ["notes/*.md"]
"""
        )
        for name in (
            "LICENSE",
            "build.zig",
            "src/core.zig",
            "backend/zigforge/__init__.py",
            "notes/doc.md",
            "lib/demo/__init__.py",
            "lib/demo/py.typed",
            "lib/demo/old.so",
            "lib/demo/old.pyd",
            "lib/demo/__pycache__/old.pyc",
        ):
            file = Path(name)
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(b"")
        self.ext = "_fast" + sysconfig.get_config_var("EXT_SUFFIX")

    def fake_build(self, command, **kwargs):
        self.assertTrue(kwargs["check"])
        self.assertIn(f"-Dpython={sys.executable}", command)
        prefix = Path(command[command.index("--prefix") + 1])
        (prefix / self.ext).write_bytes(b"native")

    def test_sdist_and_metadata_without_zig(self):
        with patch.dict(os.environ, ZIG="does-not-exist"):
            archive = backend.build_sdist("dist")
            info = backend.prepare_metadata_for_build_wheel("metadata")
        self.assertEqual(info, "demo_module-1.2.3.dist-info")
        with tarfile.open(Path("dist") / archive) as tar:
            names = {s.partition("/")[2] for s in tar.getnames()}
            self.assertEqual(
                names,
                {
                    "PKG-INFO",
                    "pyproject.toml",
                    "LICENSE",
                    "build.zig",
                    "src/core.zig",
                    "lib/demo/__init__.py",
                    "lib/demo/py.typed",
                    "notes/doc.md",
                    "backend/zigforge/__init__.py",
                },
            )
            self.assertEqual(
                tar.extractfile("demo_module-1.2.3/PKG-INFO").read(),
                (Path("metadata") / info / "METADATA").read_bytes(),
            )

    def test_sdist_accepts_an_alias_for_the_working_directory(self):
        # Simulate a noncanonical Windows temp path without requiring an 8.3
        # name or permission to create a junction on the test machine.
        alias = Path.cwd() / "src" / ".."
        with patch.object(Path, "cwd", return_value=alias):
            archive = backend.build_sdist("dist")
        with tarfile.open(Path("dist") / archive) as tar:
            self.assertIn("demo_module-1.2.3/backend/zigforge/__init__.py", tar.getnames())

    def test_sdist_rejects_files_outside_the_project(self):
        with TemporaryDirectory() as outside:
            Path(outside, "external.zig").write_text("external")
            Path("src").rename("original-src")
            try:
                Path("src").symlink_to(outside, target_is_directory=True)
            except OSError as exc:
                self.skipTest(f"Directory symlinks unavailable: {exc}")
            with self.assertRaisesRegex(ValueError, "Invalid source file"):
                backend.build_sdist("dist")

    def test_wheel(self):
        with (
            patch("shutil.which", return_value="zig"),
            patch("subprocess.run", side_effect=self.fake_build) as run,
        ):
            info = backend.prepare_metadata_for_build_wheel("metadata")
            root = Path("metadata") / info
            (root / "extra").write_bytes(b"preserve me")
            filename = backend.build_wheel(
                "dist", {"cpu": ["baseline"], "optimize": "ReleaseSmall"}, root
            )
        self.assertIn("-Doptimize=ReleaseSmall", run.call_args.args[0])
        with ZipFile(Path("dist") / filename) as archive:
            self.assertEqual(archive.read(f"demo/{self.ext}"), b"native")
            self.assertEqual(archive.read(f"{info}/extra"), b"preserve me")
            self.assertEqual(archive.read(f"{info}/licenses/LICENSE"), b"")
            self.assertIn(b"demo = demo.cli:main", archive.read(f"{info}/entry_points.txt"))
            self.assertIn(f"Tag: {resolve().tag}", archive.read(f"{info}/WHEEL").decode())
            self.assertIn(f"demo/{self.ext},sha256=", archive.read(f"{info}/RECORD").decode())
            self.assertEqual(
                {n for n in archive.namelist() if not n.startswith(info + "/")},
                {"demo/__init__.py", "demo/py.typed", f"demo/{self.ext}"},
            )

    def test_editable(self):
        with (
            patch("shutil.which", return_value="zig"),
            patch("subprocess.run", side_effect=self.fake_build),
        ):
            filename = backend.build_editable("dist")
        self.assertEqual((Path("lib/demo") / self.ext).read_bytes(), b"native")
        with ZipFile(Path("dist") / filename) as archive:
            self.assertEqual(
                archive.read("demo_module.pth").decode().strip(), str(Path("lib").resolve())
            )
            self.assertFalse(any(n.startswith("demo/") for n in archive.namelist()))

    def test_invalid_settings(self):
        with self.assertRaises(ValueError):
            backend.build_wheel("dist", {"target": ["native", "aarch64-macos"]})
        with (
            patch("zigforge.targets._host", return_value="x86_64-linux-gnu"),
            self.assertRaises(ValueError),
        ):
            backend.build_editable("dist", {"target": "aarch64-macos"})
        with (
            patch("shutil.which", return_value=None),
            self.assertRaisesRegex(RuntimeError, "Zig not found"),
        ):
            backend.build_wheel("dist")
        with (
            patch("shutil.which", return_value="zig"),
            patch("subprocess.run"),
            self.assertRaisesRegex(RuntimeError, "did not produce"),
        ):
            backend.build_wheel("dist")

    def test_failed_sdist_preserves_previous_archive(self):
        archive = Path("dist") / backend.build_sdist("dist")
        original = archive.read_bytes()
        Path("build.zig").unlink()
        with self.assertRaises(FileNotFoundError):
            backend.build_sdist("dist")
        self.assertEqual(archive.read_bytes(), original)
        self.assertEqual(list(archive.parent.iterdir()), [archive])

    def test_rebuilding_sdist_does_not_include_itself(self):
        path = Path("pyproject.toml")
        path.write_text(path.read_text().replace('["notes/*.md"]', '["dist/*", "notes/*.md"]'))
        archive = Path("dist") / backend.build_sdist("dist")
        original = archive.read_bytes()
        backend.build_sdist("dist")
        self.assertEqual(archive.read_bytes(), original)

    def test_rejects_inconsistent_metadata_before_compiling(self):
        info = backend.prepare_metadata_for_build_editable("metadata")
        root = Path("metadata") / info
        (root / "WHEEL").write_text("Tag: py3-none-any\n")
        with patch("subprocess.run") as run, self.assertRaisesRegex(ValueError, "wheel target"):
            backend.build_editable("dist", metadata_directory=root)
        run.assert_not_called()
        self.assertFalse((Path("lib/demo") / self.ext).exists())

    def test_invalid_config(self):
        path = Path("pyproject.toml")
        original = path.read_text()
        for before, after, message in (
            ("[tool.zigforge]", "[tool.other]", "tool.zigforge"),
            ("module-name", "module-nam", "module-nam"),
            ('"demo._fast"', "false", "module-name"),
            ('"demo._fast"', '"_native"', "module-name"),
            ('"lib"', '"../lib"', "project-relative"),
            ('"lib"', "[]", "python-source"),
            ('["notes/*.md"]', "[123]", "sdist-include"),
        ):
            with self.subTest(after=after):
                path.write_text(original.replace(before, after))
                with self.assertRaisesRegex(ValueError, message):
                    backend.build_sdist("dist")

    def test_invalid_optimize(self):
        with (
            patch("shutil.which", return_value="zig"),
            patch("subprocess.run") as run,
            self.assertRaisesRegex(ValueError, "optimize"),
        ):
            backend.build_wheel("dist", {"optimize": "Fast"})
        run.assert_not_called()

    def test_cross_target_rejected_for_editable_metadata(self):
        with (
            patch("zigforge.targets._host", return_value="x86_64-linux-gnu"),
            self.assertRaises(ValueError),
        ):
            backend.prepare_metadata_for_build_editable("metadata", {"target": "aarch64-macos"})

    def test_custom_build_file_step_and_profiles(self):
        Path("build.zig").rename("custom.zig")
        Path("custom.zig.zon").touch()
        with Path("pyproject.toml").open("a") as stream:
            stream.write("""
build-file = "custom.zig"
build-step = "wheel"
zig-version = "0.17.1"
cpu = "baseline"
[tool.zigforge.zig-options]
simd = true
threads = 2
[tool.zigforge.release]
optimize = "ReleaseSmall"
[tool.zigforge.develop]
optimize = "Debug"
zig-options = { simd = false }
""")
        archive = backend.build_sdist("dist")
        with tarfile.open(Path("dist") / archive) as tar:
            self.assertIn("demo_module-1.2.3/custom.zig.zon", tar.getnames())
            self.assertIn("demo_module-1.2.3/custom.zig", tar.getnames())
        with (
            patch("shutil.which", return_value="zig"),
            patch("subprocess.check_output", return_value="0.17.1\n"),
            patch("subprocess.run", side_effect=self.fake_build) as run,
        ):
            backend.build_wheel("dist")
            command = run.call_args.args[0]
            self.assertEqual(command[:5], ["zig", "build", "wheel", "--build-file", "custom.zig"])
            self.assertIn("-Doptimize=ReleaseSmall", command)
            self.assertIn("-Dsimd=true", command)
            backend.build_editable("dist")
            command = run.call_args.args[0]
            self.assertIn("-Doptimize=Debug", command)
            self.assertIn("-Dsimd=false", command)
            self.assertIn("-Dthreads=2", command)
            backend.build_wheel("dist", {"optimize": "ReleaseSafe", "cpu": ["native"]})
            self.assertIn("-Doptimize=ReleaseSafe", run.call_args.args[0])
            self.assertIn("-Dcpu=native", run.call_args.args[0])

    def test_rejects_reserved_zig_options(self):
        with Path("pyproject.toml").open("a") as stream:
            stream.write('zig-options = { python = "bad" }\n')
        with self.assertRaisesRegex(ValueError, "reserved"):
            backend.build_sdist("dist")

    def test_zig_version_mismatch(self):
        with Path("pyproject.toml").open("a") as stream:
            stream.write('zig-version = "0.17.1"\n')
        with (
            patch("shutil.which", return_value="zig"),
            patch("subprocess.check_output", return_value="0.16.0\n"),
            self.assertRaisesRegex(ValueError, "Expected Zig 0.17.1"),
        ):
            backend.build_wheel("dist")

    def test_file_selection_for_wheel_and_sdist(self):
        for name in (
            "assets/deep/keep.json",
            "assets/manual.md",
            "assets/wheel.txt",
            "assets/debug.json",
            "assets/.venv/skip.json",
            "lib/demo/private/note",
            "lib/demo/deep/raw.txt",
            "lib/extra/__init__.py",
        ):
            path = Path(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        with Path("pyproject.toml").open("a") as stream:
            stream.write("""
include = ["assets/**/*.json", "lib/extra/**"]
exclude = ["**/debug.json", "lib/demo/private", "LICENSE"]
wheel-include = ["assets/wheel.txt"]
wheel-exclude = ["lib/demo/**/*.txt"]
sdist-exclude = ["notes/**"]
""")
        with (
            patch("shutil.which", return_value="zig"),
            patch("subprocess.run", side_effect=self.fake_build),
        ):
            filename = backend.build_wheel("dist")
        with ZipFile(Path("dist") / filename) as archive:
            files = set(archive.namelist())
        self.assertIn("assets/deep/keep.json", files)
        self.assertIn("assets/wheel.txt", files)
        self.assertIn("extra/__init__.py", files)
        self.assertIn("demo_module-1.2.3.dist-info/licenses/LICENSE", files)
        self.assertFalse(
            {
                "assets/debug.json",
                "assets/manual.md",
                "demo/deep/raw.txt",
                "assets/.venv/skip.json",
                "demo/private/note",
            }
            & files
        )
        with tarfile.open(Path("dist") / backend.build_sdist("dist")) as archive:
            files = {n.partition("/")[2] for n in archive.getnames()}
        self.assertTrue(
            {
                "assets/deep/keep.json",
                "assets/wheel.txt",
                "lib/extra/__init__.py",
                "lib/demo/deep/raw.txt",
                "LICENSE",
            }
            <= files
        )
        self.assertFalse({"assets/debug.json", "notes/doc.md", "lib/demo/private/note"} & files)

    def test_conflicting_wheel_paths(self):
        Path("demo").mkdir()
        Path("demo/__init__.py").touch()
        with Path("pyproject.toml").open("a") as stream:
            stream.write('include = ["demo/**"]\n')
        with self.assertRaisesRegex(ValueError, "Conflicting wheel files"):
            backend.build_wheel("dist")

    def test_invalid_wheel_options(self):
        path = Path("pyproject.toml")
        start = path.read_text()
        for line in (
            'include = ["../foo"]',
            'exclude = ["a**b"]',
            'strip = "yes"',
            'audit = "bad"',
        ):
            path.write_text(start + line)
            with self.subTest(line=line), self.assertRaises((ValueError, TypeError)):
                backend.build_sdist("dist")
        path.write_text(start)
        for key in ("strip", "audit"):
            with self.assertRaises(ValueError):
                backend.build_wheel("dist", {key: "bad"})

    def test_strip_and_audit_profiles(self):
        with Path("pyproject.toml").open("a") as stream:
            stream.write("""
strip = true
[tool.zigforge.release]
audit = "check"
[tool.zigforge.develop]
strip = false
""")
        with (
            patch("shutil.which", return_value="zig"),
            patch("subprocess.run", side_effect=self.fake_build) as run,
            patch("zigforge.backend.inspect_wheel"),
            patch("zigforge.backend.check_native") as audit,
        ):
            backend.build_wheel("dist")
            self.assertIn("-Dstrip=true", run.call_args.args[0])
            audit.assert_called_once()
            backend.build_editable("dist")
            self.assertIn("-Dstrip=false", run.call_args.args[0])
            backend.build_wheel("dist", {"audit": ["skip"], "strip": "false"})
            self.assertIn("-Dstrip=false", run.call_args.args[0])
            audit.assert_called_once()

    def test_failed_audit_does_not_publish_wheel(self):
        with (
            patch("shutil.which", return_value="zig"),
            patch("subprocess.run", side_effect=self.fake_build),
            patch("zigforge.backend.inspect_wheel"),
            patch("zigforge.backend.check_native", side_effect=ValueError("unbundled")),
            self.assertRaisesRegex(ValueError, "unbundled"),
        ):
            backend.build_wheel("dist", {"audit": "check"})
        self.assertEqual(list(Path("dist").iterdir()), [])
