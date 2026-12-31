# GitHub Actions and publishing

Run ZigForge from the extension project root. The workflow uses uv to resolve the project's build requirements. Make the version of ZigForge in `[build-system].requires` available to the runners before pushing a release tag. A local wheel path only works on the machine hosting the file.

## Generate a workflow

```sh
uvx zigforge generate-ci --stdout
uvx zigforge generate-ci github -p 3.12 3.13 3.14 3.15 --release --pypi
```

The default output is `.github/workflows/zigforge.yml`. Use `-o FILE` for another path or `--force` to replace an existing workflow. Review and commit the generated file. Rerun the generator when the supported versions or module name change.

- The only build triggers are pushes of `v*` tags and manual dispatch. Manual runs upload workflow artifacts only. On tag pushes, the tag must equal `v` followed by the project version from `uv version --short`.
- Each runner builds a native wheel from an sdist on Ubuntu, macOS or Windows and imports the installed extension in an isolated interpreter. One Linux job also uploads the source archive. Cross targets from the local build matrix are excluded from this native smoke test.
- Use `-p` for explicit Python versions, including free-threaded versions such as `3.15t`. Otherwise the generator reads `[tool.zigforge.matrix].python` or selects supported versions from 3.10 through 3.15. Stable ABI builds produce one wheel per OS and import that wheel on every selected interpreter. The default Zig version is 0.17.1. Override it with `[tool.zigforge].zig-version`.

## Enable publishing

Both publishing options are independent and disabled by default. They run only after the entire build matrix succeeds, use the tested artifacts and check that the tag still resolves to the triggering commit.

- `--release` gives the release job `contents: write`. It creates a GitHub Release with generated notes or replaces matching assets on an existing release.
- `--pypi` gives only the PyPI job `id-token: write`. Register a [PyPI Trusted Publisher](https://docs.pypi.org/trusted-publishers/adding-a-publisher/) for the repository owner, repository name, workflow filename (default `zigforge.yml`) and environment `pypi`. Configure the GitHub environment and tag rules to restrict who can publish. The workflow invokes `uv publish --trusted-publishing always` without a stored API token.

For ZigForge's own repository, the workflow filename is `build.yml`. Tag pushes create GitHub Releases after the backend and cross-platform tests pass. Each release contains the wheel, the sdist and a `SHA256SUMS` file. Download all three into the same folder and run `sha256sum -c SHA256SUMS` to check both files. Set the repository variable `PUBLISH_PYPI=true` after configuring the trusted publisher to enable PyPI uploads.

## Publish locally

```sh
uv build
uvx zigforge publish --dry-run
uvx zigforge publish --index testpypi --dist-dir dist --dry-run
```

The command selects wheels and source archives matching the current project name and version. It verifies the wheels and delegates to [uv publish](https://docs.astral.sh/uv/guides/package/). The dry run can contact the configured index. Remove `--dry-run` to upload. Configure a named index through uv, and supply credentials through uv's environment or keyring. The `--trusted-publishing` options are `automatic` (default), `always` and `never`.
