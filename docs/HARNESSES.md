# Agents and MCP

`kavryn init` adds hooks for the agents it finds. Choose with `--harness codex`, which you can repeat. `kavryn uninstall` removes only Kavryn's hooks.

Everyone who uses a repository with these hooks needs `kavryn` installed. In Claude Code, `kavryn init --local` writes to your personal settings file instead.

| Moment | What Kavryn does |
|---|---|
| Session start | Tells the agent which actions exist |
| Before a shell command | Blocks declared actions and names the `kavryn run` command to use |
| Agent finishes | Runs the `[done]` checks |

Other commands pass through and aren't logged.

## Differences

| | Claude Code | Codex | Gemini CLI | Cursor |
|---|---|---|---|---|
| Settings file | `.claude/settings.json` | `.codex/hooks.json` | `.gemini/settings.json` | `.cursor/hooks.json` |
| Tested in a live session | Yes, 2.1.357 | Yes, 0.180.0 | No | No |
| If the hook itself can't start | Command is blocked (2.1.295+) | **Command probably runs** | Command runs | Command is blocked |
| Shows you the final "Verified" note | Yes | Yes | Yes | No |

**Codex** skips new or changed hooks until you trust the project and approve them in `/hooks`. `kavryn doctor` warns you if they have never run. Its sandbox also blocks the network, so Kavryn refuses network actions there before starting. Let Codex run that `kavryn` command outside the sandbox.

## What the redirect can miss

Kavryn recognises a command through `&&`, pipes, `sudo`, `uv run`, `python -m`, `bash -c`, `$(...)` and PowerShell. It can't see inside scripts, aliases, variables used as program names, or code such as `python -c`. It is there to stop mistakes.

If it can't read a command that mentions a declared program, it blocks it and asks the agent to simplify.

## MCP

For agents without hooks:

```json
{ "mcpServers": { "kavryn": { "command": "kavryn", "args": ["mcp"] } } }
```

Start it inside the project. Each action becomes a tool such as `run_migrate`, and `kavryn_status` lists runs. MCP offers the actions but **can't block raw commands or run the finish checks**. Tool calls also have their own time limits, so raise yours for slow actions.

## Any other agent, CI, or by hand

`kavryn run <action> --json` prints one JSON object and uses the exit codes in the README.
