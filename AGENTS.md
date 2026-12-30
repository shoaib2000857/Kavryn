# Instructions for coding agents

Kavryn gives coding agents verified, undoable actions. Read `README.md`, `SECURITY.md` and the newest entries in `docs/DECISIONS.md` first.

| Path | Contents |
|---|---|
| `src/kavryn/runner.py` | One run, from capture to receipt |
| `src/kavryn/guard.py`, `matcher.py`, `quick.py` | What the hooks decide |
| `src/kavryn/harness/` | Format translation only, no policy |
| `src/kavryn/engine/` | Transactions, policy, journal |
| `packages/npm/` | JavaScript client |
| `examples/cyber-defense/` | Example application, never published |

Rules:

- Kavryn never executes text written by a model. Commands come from a trusted `kavryn.toml`.
- Anything uncertain is reported as uncertain. Never turn an unknown state into success or "undone".
- `quick.py` may only answer "certainly allowed". Hook code must not import the engine.
- Write a failing test first. Run the commands in `CONTRIBUTING.md` before you finish.
- Do not publish, push or change release settings unless the owner asks.
- In the cyber-defense example, only use local fixtures and authorised targets.
