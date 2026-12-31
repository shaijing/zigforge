"""Exercise release automation without network access or credentials."""

import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from zigforge import build_sdist
from zigforge.abi import ABI
from zigforge.cli import main
from zigforge.project import Project
from zigforge.release import workflow
from zigforge.scaffold import init


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(directory.name)

    def invoke(self, *args):
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(StringIO()):
            code = main([*args, "--json"])
        result = json.loads(output.getvalue())
        self.assertEqual(result["ok"], code == 0)
        return result

    def test_generate_preserves_existing_file(self):
        init(Path(), "demo")
        result = self.invoke("generate-ci")
        path = Path(".github/workflows/zigforge.yml")
        self.assertEqual(Path(result["output"]), path)
        original = path.read_text()
        self.assertIn('tags: ["v*"]', original)
        self.assertIn("workflow_dispatch:", original)
        self.assertIn('MODULE: "demo._native"', original)
        self.assertNotIn("contents: write", original)
        self.assertNotIn("id-token:", original)
        self.assertFalse(self.invoke("generate-ci", "--release")["ok"])
        self.assertEqual(path.read_text(), original)
        self.assertTrue(self.invoke("generate-ci", "github", "--force", "--release")["ok"])
        self.assertIn("gh release create", path.read_text())
        self.assertNotIn("uv publish", path.read_text())

    def test_release_permissions_and_tags(self):
        init(Path(), "demo", abi=ABI.parse("abi3.abi3t"))
        result = self.invoke("generate-ci", "--stdout", "--release", "--pypi")
        data = result["output"]
        self.assertFalse(Path(".github").exists())
        self.assertIn('python: ["3.15"]', data)
        self.assertIn("for version in 3.15 3.15t", data)
        self.assertIn('test "$GITHUB_REF_NAME" = "v$(uv version --short)"', data)
        self.assertEqual(data.count("github.event_name == 'push'"), 2)
        self.assertEqual(data.count("needs: build"), 2)
        build, others = data.split("\n  release:")
        release, pypi = others.split("\n  pypi:")
        self.assertNotIn("write", build)
        self.assertNotIn("id-token", release)
        self.assertNotIn("contents: write", pypi)
        self.assertIn("id-token: write", pypi)
        self.assertIn("uv publish --trusted-publishing always dist/*", pypi)

    def test_matrix_and_input_validation(self):
        init(Path(), "demo", abi=ABI.parse("abi3", "3.12"))
        with Path("pyproject.toml").open("a") as stream:
            stream.write('\n[tool.zigforge.matrix]\npython = ["3.12", "3.14"]\n')
        project = Project()
        data = workflow(project)
        self.assertIn('python: ["3.12"]', data)
        self.assertIn("for version in 3.12 3.14", data)
        for invalid in ("3.11", "3.15t", "3.13; echo", "3.13\n", "python3"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                workflow(project, [invalid])

    def test_publish_filters_by_distribution_and_version(self):
        init(Path(), "demo")
        out = Path("packages")
        sdist = build_sdist(out)
        for name in ("other-0.1.0.tar.gz", "demo-0.2.0.tar.gz", "README.md"):
            (out / name).touch()
        with patch("subprocess.run") as run:
            result = self.invoke(
                "publish", "--dist-dir", str(out), "--index", "testpypi", "--dry-run"
            )
        self.assertTrue(result["ok"])
        self.assertEqual(result["artifacts"], [str((out / sdist).resolve())])
        self.assertEqual(
            run.call_args.args[0],
            [
                "uv",
                "publish",
                "--trusted-publishing",
                "automatic",
                "--index",
                "testpypi",
                "--dry-run",
                *result["artifacts"],
            ],
        )

    def test_publish_rejects_empty_or_broken_distributions(self):
        init(Path(), "demo")
        Path("dist").mkdir()
        with patch("subprocess.run") as run:
            self.assertFalse(self.invoke("publish", "--dry-run")["ok"])
            Path("dist/demo-0.1.0-py3-none-any.whl").write_bytes(b"broken")
            self.assertFalse(self.invoke("publish", "--dry-run")["ok"])
        run.assert_not_called()
