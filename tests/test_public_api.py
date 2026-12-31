"""Compatibility checks for the installed ZigForge 1.x interfaces."""

import inspect
import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.metadata import version
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

import zigforge
from zigforge.cli import main


class PublicAPITests(unittest.TestCase):
    def test_hook_signatures(self):
        wheel = "(wheel_directory, config_settings=None, metadata_directory=None)"
        metadata = "(metadata_directory, config_settings=None)"
        hooks = {
            "build_sdist": "(sdist_directory, config_settings=None)",
            "build_wheel": wheel,
            "build_editable": wheel,
            "prepare_metadata_for_build_wheel": metadata,
            "prepare_metadata_for_build_editable": metadata,
        }
        for kind in ("sdist", "wheel", "editable"):
            hooks["get_requires_for_build_" + kind] = "(config_settings=None)"
        self.assertLessEqual({"__version__", *hooks}, set(zigforge.__all__))
        for name, expected in hooks.items():
            with self.subTest(name=name):
                signature = inspect.signature(getattr(zigforge, name))
                self.assertEqual(
                    str(signature.replace(return_annotation=inspect.Signature.empty)), expected
                )

    def test_static_requirements(self):
        for hook in (
            zigforge.get_requires_for_build_sdist,
            zigforge.get_requires_for_build_wheel,
            zigforge.get_requires_for_build_editable,
        ):
            self.assertEqual(hook(), [])
            self.assertEqual(hook(config_settings={"abi": "abi3"}), [])

    def test_installed_version(self):
        self.assertEqual(zigforge.__version__, version("zigforge"))
        output = StringIO()
        with redirect_stdout(output), self.assertRaises(SystemExit) as stopped:
            main(["--version"])
        self.assertEqual(stopped.exception.code, 0)
        self.assertEqual(output.getvalue().strip(), f"zigforge {zigforge.__version__}")

    def test_cli_results(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(directory.name)

        def invoke(code, *args):
            output = StringIO()
            with redirect_stdout(output), redirect_stderr(StringIO()):
                self.assertEqual(main([*args, "--json"]), code)
            result = json.loads(output.getvalue())
            self.assertEqual(result["schema_version"], 1)
            self.assertEqual(result["ok"], code == 0)
            return result

        self.assertIn("error", invoke(1, "check"))
        self.assertEqual(invoke(2, "build", "--abi", "bad")["kind"], "ArgumentError")
        self.assertEqual(invoke(0, "init", "--name", "demo")["abi"], "native")
        self.assertEqual(invoke(0, "check")["project"], "demo-0.1.0")
        result = invoke(0, "build", "--sdist")
        self.assertEqual(result["command"], "build")
        self.assertEqual(result["artifacts"], [str(Path("dist/demo-0.1.0.tar.gz"))])
        self.assertTrue(Path(result["artifacts"][0]).is_file())
