"""Exercise the CLI in disposable projects, including templates from installed wheels."""

import os
import tarfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from zigforge.cli import main


class CliTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(temp.name)
        self.stdout = StringIO()
        self.stderr = StringIO()

    def invoke(self, *args):
        with redirect_stdout(self.stdout), redirect_stderr(self.stderr):
            return main(args)

    def test_init_sdist(self):
        self.assertEqual(self.invoke("init", "my-app"), 0)
        os.chdir("my-app")
        with patch.dict(os.environ, ZIG="missing"):
            self.assertEqual(self.invoke("build", "--sdist", "-o", "output"), 0)
        with tarfile.open("output/my_app-0.1.0.tar.gz") as archive:
            self.assertEqual(
                {member.name.partition("/")[2] for member in archive},
                {
                    "pyproject.toml",
                    "src/main.zig",
                    "src/my_app/__init__.py",
                    "PKG-INFO",
                },
            )

    def test_init_preserves_existing_files(self):
        Path("build.zig").write_text("existing")
        self.assertEqual(self.invoke("init", ".", "--name", "demo"), 1)
        self.assertIn("not empty", self.stderr.getvalue())
        self.assertEqual(Path("build.zig").read_text(), "existing")
        self.assertFalse(Path("pyproject.toml").exists())

    def test_init_rejects_invalid_names(self):
        for name in ("class", "42demo", "../other", ""):
            with self.subTest(name=name):
                self.assertEqual(self.invoke("init", "output", "--name", name), 1)
                self.assertFalse(Path("output").exists())

    def test_wheel_options(self):
        with patch("zigforge.cli.build_wheel", return_value="project.whl") as build:
            self.assertEqual(
                self.invoke("build", "--target", "aarch64-macos", "--optimize", "ReleaseSmall"),
                0,
            )
        build.assert_called_once_with(
            Path("dist"), {"target": "aarch64-macos", "optimize": "ReleaseSmall"}
        )

    def test_develop(self):
        self.assertEqual(self.invoke("init", "--name", "my-app"), 0)
        with patch("subprocess.run") as run:
            self.assertEqual(self.invoke("develop", "-p", "3.13", "--cpu", "baseline"), 0)
        command = run.call_args.args[0]
        self.assertEqual(command[:2], ["uv", "sync"])
        self.assertIn("my_app:target=native", command)
        self.assertIn("my_app:cpu=baseline", command)
        self.assertIn("3.13", command)

    def test_missing_config_has_readable_error(self):
        Path("pyproject.toml").write_text('[project]\nname="demo"\nversion="1"\n')
        self.assertEqual(self.invoke("build"), 1)
        self.assertIn("[tool.zigforge]", self.stderr.getvalue())

    def test_check_does_not_compile(self):
        self.invoke("init", "--name", "demo")
        with patch("subprocess.run") as run:
            self.assertEqual(self.invoke("check"), 0)
            Path("src/main.zig").unlink()
            self.assertEqual(self.invoke("check"), 1)
            self.assertIn("main.zig", self.stderr.getvalue())
        run.assert_not_called()

    def test_doctor_reports_multiple_errors(self):
        with (
            patch("shutil.which", return_value=None),
            patch("subprocess.check_output", return_value="uv 1"),
        ):
            self.assertEqual(self.invoke("doctor"), 1)
        report = self.stdout.getvalue()
        self.assertIn("[error] project", report)
        self.assertIn("Zig not found", report)
        self.assertIn("uv 1", report)

    def test_clean_scoped_and_dry_run(self):
        self.invoke("init", "--name", "demo")
        artifacts = [
            Path("dist/demo-0.1.0-py3-none-any.whl"),
            Path("dist/demo-0.1.0.tar.gz"),
            Path("src/demo/_native.cpython-313-x86_64-linux-gnu.so"),
            Path("src/demo/_native.cp313-win_amd64.pyd"),
        ]
        keep = [
            Path("dist/demo_extra-0.1.0-py3-none-any.whl"),
            Path("dist/notes.txt"),
            Path("src/demo/_native.py"),
            Path("src/demo/user.so"),
            Path(".venv/pyvenv.cfg"),
        ]
        cache = Path(".zig-cache/test")
        for path in [*artifacts, *keep, cache]:
            path.parent.mkdir(exist_ok=True)
            path.touch()
        self.assertEqual(self.invoke("clean", "--dry-run", "--cache"), 0)
        self.assertTrue(all(path.exists() for path in [*artifacts, cache]))
        self.assertEqual(self.invoke("clean"), 0)
        self.assertFalse(any(path.exists() for path in artifacts))
        self.assertTrue(cache.exists())
        self.assertEqual(self.invoke("clean", "--cache"), 0)
        self.assertFalse(cache.exists())
        self.assertTrue(all(path.exists() for path in keep))

    def test_clean_does_not_follow_output_links(self):
        self.invoke("init", "--name", "demo")
        with TemporaryDirectory() as other:
            archive = Path(other, "demo-0.1.0.tar.gz")
            archive.touch()
            try:
                Path("dist").symlink_to(other, target_is_directory=True)
            except OSError as exc:
                self.skipTest(str(exc))
            self.assertEqual(self.invoke("clean"), 1)
            self.assertTrue(archive.exists())

    def test_python_subcommand_delegates_to_uv(self):
        with patch("subprocess.run") as run:
            run.return_value.returncode = 0
            self.assertEqual(self.invoke("python", "list", "--only-installed"), 0)
            run.assert_called_once_with(["uv", "python", "list", "--only-installed"], check=False)

    def test_matrix_cli_overrides_and_dry_run(self):
        self.invoke("init", "--name", "demo")
        with Path("pyproject.toml").open("a") as stream:
            stream.write("""
[tool.zigforge.matrix]
python = ["3.10"]
targets = ["native"]
jobs = 1
""")
        with patch("subprocess.check_output", return_value='["cpython", "3.12.4", false]') as probe:
            self.assertEqual(
                self.invoke(
                    "build", "--matrix", "-p", "3.12", "--target", "all", "-j", "2", "--dry-run"
                ),
                0,
            )
            self.assertIn("--no-python-downloads", probe.call_args.args[0])
        self.assertIn("9 wheel(s), up to 2", self.stdout.getvalue())
        self.assertIn("CPython 3.12", self.stdout.getvalue())
        self.assertFalse(Path("dist").exists())

    def test_bad_matrix_settings(self):
        self.invoke("init", "--name", "demo")
        path = Path("pyproject.toml")
        start = path.read_text()
        for invalid in (
            "jobs = true",
            "jobs = 0",
            "python = []",
            'targets = ["bad"]',
            'python = "3.11"',
        ):
            with self.subTest(invalid=invalid):
                path.write_text(start + "\n[tool.zigforge.matrix]\n" + invalid)
                self.assertEqual(self.invoke("check"), 1)

    def test_init_with_build_zig(self):
        self.assertEqual(self.invoke("init", "--name", "example", "--build-zig"), 0)
        self.assertIn('const zigforge = @import("zigforge.zig")', Path("build.zig").read_text())
        self.assertIn("pub fn addExtension", Path("zigforge.zig").read_text())
        self.assertEqual(self.invoke("build", "--sdist"), 0)
        with tarfile.open("dist/example-0.1.0.tar.gz") as archive:
            for name in ("build.zig", "zigforge.zig"):
                self.assertEqual(
                    archive.extractfile(f"example-0.1.0/{name}").read(), Path(name).read_bytes()
                )

    def test_generated_zig_sources_keep_lf_on_windows(self):
        self.assertEqual(self.invoke("init", "--name", "example", "--build-zig"), 0)
        attributes = Path(".gitattributes").read_text().splitlines()
        self.assertIn("*.zig text eol=lf", attributes)
        self.assertIn("*.zon text eol=lf", attributes)
        for name in ("src/main.zig", "build.zig", "zigforge.zig"):
            with self.subTest(name=name):
                self.assertNotIn(b"\r", Path(name).read_bytes())

    def test_generate_build_uses_config_and_preserves_files(self):
        self.invoke("init", "--name", "example")
        path = Path("pyproject.toml")
        path.write_text(
            path.read_text().replace(
                'example._native"',
                '''example._fast"
root-source-file = "native/entry.zig"
build-step = "compile-ext"''',
            )
        )
        Path("native").mkdir()
        Path("src/main.zig").rename("native/entry.zig")
        self.assertEqual(self.invoke("build", "--sdist"), 0)
        with tarfile.open("dist/example-0.1.0.tar.gz") as archive:
            self.assertIn("example-0.1.0/native/entry.zig", archive.getnames())
        self.assertEqual(self.invoke("generate-build"), 0)
        script = Path("build.zig").read_text()
        self.assertIn('.name = "_fast"', script)
        self.assertIn('b.path("native/entry.zig")', script)
        self.assertIn('.step_name = "compile-ext"', script)
        self.assertNotIn(str(Path.cwd()), script)
        Path("build.zig").write_text("user edited")
        self.assertEqual(self.invoke("generate-build"), 1)
        self.assertEqual(Path("build.zig").read_text(), "user edited")

    def test_helper_only_preserves_build_script(self):
        Path("build.zig").write_text("custom")
        self.assertEqual(self.invoke("generate-build", "--helper-only"), 0)
        self.assertIn("pub fn installExtension", Path("zigforge.zig").read_text())
        self.assertEqual(Path("build.zig").read_text(), "custom")
        self.assertEqual(self.invoke("generate-build", "--helper-only"), 1)

    def test_explicit_missing_script_does_not_fall_back(self):
        self.invoke("init", "--name", "demo")
        path = Path("pyproject.toml")
        path.write_text(
            path.read_text().replace(
                "[tool.zigforge]", '[tool.zigforge]\nbuild-file = "missing.zig"'
            )
        )
        self.assertEqual(self.invoke("check"), 1)
        self.assertIn("missing.zig", self.stderr.getvalue())
        self.assertEqual(self.invoke("generate-build"), 1)
        self.assertFalse(Path("build.zig").exists())
        self.assertFalse(Path("zigforge.zig").exists())

    def test_auto_build_rejects_external_entry(self):
        self.invoke("init", "--name", "demo")
        path = Path("pyproject.toml")
        path.write_text(
            path.read_text().replace(
                "[tool.zigforge]", '[tool.zigforge]\nroot-source-file = "../other.zig"'
            )
        )
        self.assertEqual(self.invoke("check"), 1)
        self.assertIn("project-relative", self.stderr.getvalue())

    def test_automatic_build_uses_temporary_script(self):
        self.invoke("init", "--name", "demo")
        scripts = []

        def compile_zig(command, *, check, stdout):
            path = Path(command[command.index("--build-file") + 1])
            scripts.append(path)
            self.assertTrue(path.is_absolute())
            self.assertIn("main.zig", path.read_text())
            self.assertTrue(path.with_name("zigforge.zig").is_file())
            suffix = next(
                arg.split("=", 1)[1] for arg in command if arg.startswith("-Dextension-suffix=")
            )
            prefix = Path(command[command.index("--prefix") + 1])
            (prefix / ("_native" + suffix)).write_bytes(b"extension")

        with (
            patch("shutil.which", return_value="zig"),
            patch("subprocess.run", side_effect=compile_zig),
        ):
            self.assertEqual(self.invoke("build"), 0)
        self.assertEqual(len(scripts), 1)
        self.assertFalse(scripts[0].exists())
        self.assertFalse(Path("build.zig").exists())
        self.assertFalse(Path("zigforge.zig").exists())
