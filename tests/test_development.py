"""Check incremental builds, source monitoring and machine-readable results."""

import json
import os
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from zigforge import build_wheel
from zigforge.cli import main
from zigforge.development import snapshot, watch
from zigforge.scaffold import init


class DevelopmentTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(directory.name)
        init(Path(), "demo")

    def invoke(self, *args):
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(StringIO()):
            code = main(["--json", *args])
        result = json.loads(output.getvalue())
        self.assertEqual(result["ok"], code == 0)
        return result

    def test_incremental_cache_hit_and_invalidation(self):
        def compile_zig(command, **kwargs):
            directory = Path(command[command.index("--prefix") + 1])
            suffix = next(
                arg.split("=", 1)[1] for arg in command if arg.startswith("-Dextension-suffix=")
            )
            (directory / ("_native" + suffix)).write_bytes(b"extension")

        settings = {"incremental": "true"}
        with (
            patch("zigforge.compiler.find_zig", return_value="zig"),
            patch("zigforge.compiler.zig_version", return_value="0.17.1") as version,
            patch("subprocess.run", side_effect=compile_zig) as zig,
        ):
            wheel = build_wheel("dist", settings)
            self.assertEqual(build_wheel("other", settings), wheel)
            self.assertEqual(zig.call_count, 1)
            Path("src/main.zig").write_text("// changed")
            build_wheel("dist", settings)
            self.assertEqual(zig.call_count, 2)
            build_wheel("dist", {**settings, "cpu": "native"})
            self.assertEqual(zig.call_count, 3)
            version.return_value = "0.18.0"
            build_wheel("dist", settings)
            self.assertEqual(zig.call_count, 4)
            build_wheel("dist", {"incremental": "false"})
            self.assertEqual(zig.call_count, 5)
            self.assertTrue(self.invoke("clean", "--cache")["ok"])
            build_wheel("dist", settings)
            self.assertEqual(zig.call_count, 6)
            with self.assertRaisesRegex(ValueError, "incremental"):
                build_wheel("dist", {"incremental": "invalid"})

    def test_failed_compilation_is_not_cached(self):
        with (
            patch("zigforge.compiler.find_zig", return_value="zig"),
            patch("zigforge.compiler.zig_version", return_value="0.17.1"),
            patch("zigforge.compiler._build", side_effect=RuntimeError("compile failed")) as build,
        ):
            for _ in range(2):
                report = self.invoke("build", "--incremental")
                self.assertFalse(report["ok"])
                self.assertEqual(report["error"], "compile failed")
            self.assertEqual(build.call_count, 2)

    def test_snapshot_ignores_generated_files(self):
        initial = snapshot()
        for name in (
            "src/demo/_native.abi3.so",
            "src/demo/_native.pyd",
            ".zig-cache/o/example.zig",
            "dist/demo-0.1.tar.gz",
            "src/demo/__pycache__/demo.pyc",
        ):
            path = Path(name)
            path.parent.mkdir(exist_ok=True, parents=True)
            path.touch()
        self.assertEqual(snapshot(), initial)
        Path("tests").mkdir()
        test = Path("tests/test_demo.py")
        test.touch()
        self.assertNotEqual(snapshot(), initial)
        test.unlink()
        self.assertEqual(snapshot(), initial)
        Path("pyproject.toml").write_text("[project")
        self.assertNotEqual(snapshot(), initial)

    def test_watch_coalesces_changes_and_survives_failure(self):
        run = Mock(side_effect=[1, 0])
        with (
            patch("zigforge.development.snapshot", side_effect=[0, 0, 1, 2, 2, KeyboardInterrupt]),
            patch("time.sleep"),
            redirect_stderr(StringIO()),
        ):
            self.assertEqual(watch(0.1, run), 0)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(self.invoke("watch", "--interval", "0")["kind"], "ArgumentError")

    def test_watch_incremental_default(self):
        with (
            patch("zigforge.cli.watch", side_effect=lambda interval, run: run()),
            patch("subprocess.run") as run,
        ):
            self.assertTrue(self.invoke("watch")["ok"])
            self.assertIn("demo:incremental=true", run.call_args.args[0])
            self.assertTrue(self.invoke("develop", "--watch", "--no-incremental")["ok"])
            self.assertIn("demo:incremental=false", run.call_args.args[0])

    def test_test_command(self):
        with patch("subprocess.run") as run:
            report = self.invoke("test", "-p", "3.13")
            self.assertIn("demo._native", report["test"][-1])
            self.assertIn("3.13", run.call_args_list[0].args[0])
            Path("tests").mkdir()
            Path("tests/test_example.py").touch()
            self.assertIn("unittest", self.invoke("test")["test"])
            command = ["pytest", "-k", "hello world"]
            self.assertTrue(self.invoke("test", "--", *command)["ok"])
            self.assertEqual(run.call_args.args[0], ["uv", "run", "--no-sync", "--", *command])

    def test_test_command_failure(self):
        with patch(
            "subprocess.run",
            side_effect=[None, subprocess.CalledProcessError(3, ["zig", "build", "test"])],
        ):
            report = self.invoke("test", "--", "zig", "build", "test")
        self.assertFalse(report["ok"])
        self.assertEqual(report["exit_code"], 3)

    def test_diagnostics_and_dry_run(self):
        self.assertEqual(self.invoke("check")["project"], "demo-0.1.0")
        plan = self.invoke("build", "--dry-run")
        self.assertEqual(len(plan["jobs"]), 1)
        self.assertEqual(plan["artifacts"], [])
        self.assertEqual(plan["jobs"][0]["target"], "native")
        self.assertFalse(Path("dist").exists())
        with (
            patch("zigforge.maintenance.find_zig", side_effect=RuntimeError("missing Zig")),
            patch("subprocess.check_output", return_value="uv 1"),
        ):
            report = self.invoke("doctor")
        self.assertFalse(report["ok"])
        self.assertEqual(report["checks"]["Zig"]["error"], "missing Zig")
        self.assertTrue(report["checks"]["uv"]["ok"])
        self.assertTrue(report["checks"]["project"]["ok"])
