# Contributing

You need Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```sh
uv sync --extra dev
uv run pytest
uv run ruff format . && uv run ruff check .
uv run mypy
```

For the JavaScript client: `cd packages/npm && node --test`, with `kavryn` on your PATH or `KAVRYN_PROGRAM` set.

The cyber-defense example has its own tests. In `examples/cyber-defense`, run `../../.venv/bin/python -m pytest`. Its integration tests need Docker.

## Adding a harness

An adapter only translates that harness's JSON. Add a format to `src/kavryn/harness/formats.py` and its settings to `src/kavryn/harness/setup.py`. The shared contract tests then cover it. Say in `docs/HARNESSES.md` whether you tested it in a live session.

## Ground rules

- Fix a bug by first adding a test that fails.
- Never report success that wasn't checked, in code or in documentation.
- Record changes to security boundaries in `docs/DECISIONS.md`.
- Never commit credentials or private data.

Contributions are accepted under Apache-2.0.
