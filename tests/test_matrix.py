"""Exercise uv selection, compatibility filtering and bounded concurrent builds."""

import json
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import patch

from packaging.specifiers import SpecifierSet
from packaging.version import Version

from zigforge.interpreter import Interpreter, discover, select
from zigforge.matrix import Job, build_matrix, plan


class SelectionTests(unittest.TestCase):
    def test_find_compatible_installed_interpreters(self):
        def record(path, version, variant="default"):
            return {
                "implementation": "cpython",
                "version": version,
                "path": path,
                "variant": variant,
            }

        installed = [
            record("system", "3.13.2"),
            record("managed", "3.13.2"),
            record("older", "3.13.1"),
            record("threaded", "3.13.2", "freethreaded"),
            record("too-old", "3.9.12"),
            record("too-new", "3.15.0"),
            record("pypy", "3.12.2") | {"implementation": "pypy"},
        ]
        with (
            patch("subprocess.check_output", return_value=json.dumps(installed)) as uv,
            patch("zigforge.interpreter._has_headers", side_effect=lambda p: p != "system"),
            redirect_stderr(StringIO()),
        ):
            selected = discover(SpecifierSet(">=3.11,<3.15"))
        self.assertIn("--only-installed", uv.call_args.args[0])
        self.assertEqual([p.request for p in selected], ["managed", "threaded"])
        self.assertEqual([p.label for p in selected], ["3.13", "3.13t"])

    def test_explicit_incompatible_python(self):
        with (
            patch("subprocess.check_output", return_value='["cpython","3.11.1",false]'),
            self.assertRaisesRegex(ValueError, "Unsupported CPython"),
        ):
            select("3.11", SpecifierSet(">=3.12"), dry_run=True)

    def setUp(self):
        self.project = SimpleNamespace(
            config=SimpleNamespace(base={}), metadata=SimpleNamespace(requires_python=None)
        )

    def test_target_aliases_and_threads(self):
        versions = [
            Interpreter("3.13", Version("3.13.1"), False),
            Interpreter("3.13t", Version("3.13.1"), True),
        ]
        with (
            patch("zigforge.targets._host", return_value="x86_64-linux-gnu"),
            patch("zigforge.matrix.discover", return_value=versions),
            redirect_stderr(StringIO()),
        ):
            jobs = plan(
                self.project,
                requests=None,
                targets=["native", "x86_64-linux-gnu", "all"],
                find=True,
                dry_run=True,
            )
        self.assertEqual(len(jobs), 10)
        self.assertEqual([job.target for job in jobs if job.python.threaded], ["native"])

    def test_explicit_threaded_cross_build_fails(self):
        python = Interpreter("3.13t", Version("3.13.1"), True)
        with (
            patch("zigforge.targets._host", return_value="x86_64-linux-gnu"),
            patch("zigforge.matrix.select", return_value=python),
            self.assertRaisesRegex(ValueError, "cannot cross-compile"),
        ):
            plan(
                self.project,
                requests=["3.13t"],
                targets=["aarch64-macos"],
                find=False,
                dry_run=True,
            )

    def test_windows_arm64_excluded_from_python_310_all(self):
        python = Interpreter("3.10", Version("3.10.21"), False)
        with patch("zigforge.matrix.select", return_value=python), redirect_stderr(StringIO()):
            jobs = plan(self.project, requests=["3.10"], targets=["all"], find=False, dry_run=True)
            self.assertEqual(len(jobs), 8)
            self.assertNotIn("aarch64-windows-gnu", [job.target for job in jobs])
            with self.assertRaisesRegex(ValueError, "3.11"):
                plan(
                    self.project,
                    requests=["3.10"],
                    targets=["arm64-windows-gnu"],
                    find=False,
                    dry_run=True,
                )

    def test_patch_collision(self):
        with (
            patch(
                "zigforge.matrix.select",
                side_effect=[
                    Interpreter("3.12.1", Version("3.12.1"), False),
                    Interpreter("3.12.2", Version("3.12.2"), False),
                ],
            ),
            self.assertRaisesRegex(ValueError, "same CPython"),
        ):
            plan(
                self.project, requests=["3.12.1", "3.12.2"], targets=None, find=False, dry_run=False
            )


class BuildTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.output = Path(temp.name)
        self.jobs = [
            Job(Interpreter(version, Version(version), False), "native")
            for version in ("3.11", "3.12")
        ]

    def test_parallel_isolated_wheel_builds(self):
        barrier = Barrier(2, timeout=10)

        def build(command, *, check, stdout):
            self.assertTrue(check)
            self.assertEqual(command[:3], ["uv", "build", "--wheel"])
            self.assertIn("target=native", command)
            self.assertIn("optimize=ReleaseSmall", command)
            path = Path(command[command.index("--out-dir") + 1])
            path.mkdir()
            barrier.wait()
            version = command[command.index("--python") + 1]
            (path / f"demo-{version}.whl").touch()

        with patch("subprocess.run", side_effect=build), redirect_stdout(StringIO()):
            build_matrix(self.jobs, {"optimize": "ReleaseSmall"}, self.output, 2)
        self.assertEqual(
            sorted(p.name for p in self.output.iterdir()), ["demo-3.11.whl", "demo-3.12.whl"]
        )

    def test_failed_job_preserves_previous_wheels(self):
        previous = self.output / "previous.whl"
        previous.write_bytes(b"old")

        def build(job, settings, path):
            if job.python.label == "3.12":
                raise subprocess.CalledProcessError(1, "uv")
            path.mkdir()
            file = path / previous.name
            file.write_bytes(b"new")
            return file

        with (
            patch("zigforge.matrix._build", side_effect=build),
            redirect_stdout(StringIO()),
            self.assertRaisesRegex(RuntimeError, "3.12 / native"),
        ):
            build_matrix(self.jobs, {}, self.output, 2)
        self.assertEqual(previous.read_bytes(), b"old")
        self.assertEqual(list(self.output.iterdir()), [previous])
