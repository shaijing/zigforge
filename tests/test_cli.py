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
                    "build.zig",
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
