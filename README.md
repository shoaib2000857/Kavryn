# Kavryn

**Verified, undoable actions for coding agents.**

Coding agents run migrations, deploys and deletions, then tell you they worked. Sometimes they didn't.

With Kavryn you declare a risky action once, with a check and an undo. When your agent performs it, Kavryn saves the current state, runs it, checks the real result, and undoes it if the check fails.

```text
$ kavryn run deploy --version v3

  saved     python deploy.py save           exit 0
  ran       python deploy.py push v3        exit 0
  check     the new version is live         FAILED (exit 1)
  undo      python deploy.py restore        exit 0
  check     the old version is back         exit 0

UNDONE. It did not work, and the undo was checked.
```

The deploy script printed "deploy succeeded" and exited with 0. This example comes from real test sessions with Claude Code and Codex, using a throwaway project.

> **Status: alpha.** 0.2 is a redesign and has not been used widely yet. Try it on something you can afford to lose first.

## Get started

Kavryn needs Python 3.11 or later. Version 0.2 is not on PyPI yet, so install it from a checkout:

```sh
git clone https://github.com/shoaib2000857/Kavryn.git
pipx install ./Kavryn
```

In your project:

```sh
kavryn init      # adds hooks for the agents it finds, after showing you the change
```

Declare an action in `kavryn.toml`:

```toml
version = 1

[actions.migrate]
summary = "Upgrade the development database"
target  = "db:dev"
match   = ["alembic upgrade"]                  # raw commands to redirect here
capture = ["python", "ops/db.py", "dump"]
run     = ["alembic", "upgrade", "{revision}"]
undo    = ["python", "ops/db.py", "restore"]
params.revision = { pattern = "[a-z0-9_]+", default = "head" }

[[actions.migrate.check]]
name    = "schema matches models"
command = ["alembic", "check"]

[[actions.migrate.undo_check]]
name    = "restored data matches the dump"
command = ["python", "ops/db.py", "compare"]

[done]
checks = [{ name = "tests", command = ["pytest", "-q"] }]
```

Then approve it, test the setup, and prove the undo works before you need it:

```sh
kavryn trust
kavryn doctor
kavryn drill migrate
```

**Codex users:** also open `/hooks` in Codex and trust the Kavryn hooks. Codex skips them until you do.

## What it does

- **Redirects risky commands.** If the agent types `alembic upgrade head`, Kavryn blocks it and gives the agent the `kavryn run` command to use.
- **Asks the agent to look first.** Kavryn tells it that checks don't replace reading the script and data.
- **Lets the agent try again.** After an undo, it sees what failed and can fix the cause and rerun. After three failed attempts it is told to stop and ask you.
- **Reports one of five results.** Only `VERIFIED` means it passed, and Kavryn names exactly what it checked.
- **Checks the work at the end.** When the agent says it is done, Kavryn runs your `[done]` checks. If they fail, it sends the agent back, at most twice, then tells you what is still failing.
- **Survives crashes.** If a run is killed partway, that target stays blocked until someone settles it with `kavryn recover`.
- **Keeps you in charge.** Agents can't change the rules: any edit to `kavryn.toml` needs your approval again. Actions without an undo wait for you.
- **Signs a receipt** for each run, listing exactly what was checked.

| Result | Meaning | Exit code |
|---|---|---|
| `VERIFIED` | It ran and the checks you wrote passed. Nothing else was checked | 0 |
| `UNDONE` | It did not work, and the undo was checked | 10 |
| `NEEDS ATTENTION` | The real state is uncertain | 11 |
| `BLOCKED` | The action did not run | 12 |
| `WAITING FOR APPROVAL` | A person must approve it first | 13 |

## Works with

| Agent | Support |
|---|---|
| Claude Code | Hooks. Tested in live sessions |
| Codex | Hooks. Tested in live sessions |
| Gemini CLI, Cursor | Hooks, written from their documentation. **Not yet tested live** |
| Anything that supports MCP | [`kavryn mcp`](https://github.com/shoaib2000857/Kavryn/blob/main/docs/HARNESSES.md#mcp) offers your actions as tools |
| Your own agent | [Python](https://github.com/shoaib2000857/Kavryn/blob/main/docs/SDK.md) or [JavaScript](https://github.com/shoaib2000857/Kavryn/blob/main/packages/npm/README.md) |

## What it does not do

- **It is a guardrail, not a sandbox.** An agent can get around the redirect with a script or an alias. A hostile program running as you can get around everything here.
- **It is only as good as your checks.** A weak check gives you a weak `VERIFIED`. In our [second pilot](https://github.com/shoaib2000857/Kavryn/blob/main/experiments/PILOT-2.md), an agent trusted a weak check and missed a mistake that it caught without Kavryn. Kavryn now asks agents to look first, which [fixed that case](https://github.com/shoaib2000857/Kavryn/blob/main/experiments/PILOT-3.md), but good checks still matter.
- **It can't undo everything.** A sent email stays sent. You write the undo, and `kavryn drill` tells you whether it works.

## Documentation

- [Configuration](https://github.com/shoaib2000857/Kavryn/blob/main/docs/CONFIG.md): every setting, and how a run works
- [Recipes](https://github.com/shoaib2000857/Kavryn/blob/main/docs/RECIPES.md): databases, deployments, bulk file changes
- [Agents and MCP](https://github.com/shoaib2000857/Kavryn/blob/main/docs/HARNESSES.md): setup and differences for each agent
- [Python SDK](https://github.com/shoaib2000857/Kavryn/blob/main/docs/SDK.md)
- [Security and limits](https://github.com/shoaib2000857/Kavryn/blob/main/SECURITY.md)
- [Architecture decisions](https://github.com/shoaib2000857/Kavryn/blob/main/docs/DECISIONS.md)

The transaction engine underneath began as a cyber-defense project, which is now an [example](https://github.com/shoaib2000857/Kavryn/blob/main/examples/cyber-defense/README.md).

## License

Apache-2.0. Created and maintained by [Shoaib Sadiq Salehmohamed](https://github.com/shoaib2000857).
