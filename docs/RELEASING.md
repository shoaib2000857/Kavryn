# Releasing

Publishing is done by GitHub Actions when a version tag is pushed. No registry tokens are stored.

## One-time setup, by the owner

1. **GitHub:** create the environments `pypi` and `npm`, and add yourself as a required reviewer on both.
2. **PyPI:** in the `kavryn` project, add a trusted publisher: repository `shoaib2000857/Kavryn`, workflow `release.yml`, environment `pypi`.
3. **npm:** a trusted publisher can only be added to a package that already exists. Publish the first version by hand, from `packages/npm`, with `npm publish --provenance=false`. Then add the trusted publisher in the package's settings: the same repository and workflow, environment `npm`.
4. **Security contact:** set a private reporting address in `SECURITY.md`.

## Each release

1. Set the version in `pyproject.toml`, `src/kavryn/_version.py`, `packages/npm/package.json` and `CITATION.cff`. Replace "(unreleased)" with the date in `CHANGELOG.md`.
2. Run `uv lock` and `uv run python scripts/check_versions.py`.
3. Run a live session in Claude Code and in Codex. Record the versions in `docs/HARNESSES.md`.
4. Merge, and wait for CI to pass on `main`.
5. Tag and push: `git tag v0.2.0 && git push origin v0.2.0`.
6. Approve the `pypi` step, then the `npm` step.
7. Install both from the registries in a clean folder and run `kavryn doctor`.

If the version was published to npm by hand in the one-time setup, let the `npm` step fail for that version.
