# Changelog

## 0.2.0 (unreleased)

Kavryn is now a tool for verified, undoable coding-agent actions.

### Added

- `kavryn.toml`: actions with capture, checks, undo and parameters.
- `kavryn run`, `init`, `trust`, `doctor`, `drill`, `status`, `show`, `approve`, `recover`, `receipt verify` and `uninstall`.
- Hooks for Claude Code, Codex, Gemini CLI and Cursor, including checks when the agent finishes.
- `kavryn mcp`, the `@kavryn.action` Python decorator, and an npm client.
- Signed receipts (`kavryn.receipt/v2`).
- After an undo, the agent sees the failed step's output and how to try again, up to three times.
- Agents are told to look before they run an action, and `VERIFIED` names what was checked.
- A blocked action names the approved file that changed.
- `[done] always = true`, for work that git can't see.
- Python 3.11 and Windows support.

### Fixed

- Actions that failed partway were left in place. They are now undone.
- Time limits were declared but not enforced.
- Concurrent requests could exceed a call budget.
- A scope could differ from the fingerprint recorded on its case.
- Altered v1 receipts could be made to pass verification, because they were hashed but not signed.

### Changed

- **The `aegis` package and command are no longer installed.** Use `kavryn.engine` in place of `aegis.core`, `aegis.broker`, `aegis.policy`, `aegis.domain`, `aegis.evidence` and `aegis.monitoring`. Stored records stay readable.
- `kavryn demo`, `kavryn journal` and `kavryn audit` are gone. The cyber-defense example keeps them as `aegis`.
- The cyber-defense application moved to `examples/cyber-defense` and is not in the package.

## 0.1.0 (2026-09-30)

First PyPI release: the transaction engine and cyber-defense application.
