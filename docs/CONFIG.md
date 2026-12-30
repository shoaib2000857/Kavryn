# Configuration

Kavryn reads `kavryn.toml` from the current folder or the nearest parent. Unknown settings are errors, so a typo never passes silently.

## An action

```toml
version = 1

[actions.deploy]
target = "service:staging"
run    = ["./deploy.sh", "{version}"]
params.version = { pattern = "v[0-9.]+" }

[[actions.deploy.check]]
name = "the new version answers"
http = "http://localhost:8000/version"
```

| Setting | Meaning |
|---|---|
| `target` | **Required.** A short name for what this changes. Actions that share a target never run at the same time. |
| `run` | **Required.** The command, as a list of words. |
| `[[actions.NAME.check]]` | **At least one required.** Proves that the action worked. |
| `summary` | One line that tells the agent what this is for. |
| `match` | Raw commands to block and redirect here, such as `["alembic upgrade"]`. |
| `capture` | Saves the current state: a command, or `{ files = ["data/**"] }`. |
| `undo` | The command that puts the state back. |
| `[[actions.NAME.undo_check]]` | Proves that the undo worked. Required with `undo`. |
| `params.NAME` | A value the agent may choose. See [Parameters](#parameters). |
| `timeout`, `undo_timeout` | Limits such as `"30s"`, `"5m"` or `"1h"`. Default `"10m"`. |
| `approval` | `"auto"` asks a person when there is no undo. `"always"` or `"never"` override that. |
| `network` | Set to `true` if a command uses the network. HTTP checks imply it. |
| `record_output` | Set to `false` to keep command output out of `.kavryn/`. |

Commands are lists of words and never go through a shell, so pipes and `&&` don't work in them. Put those in a script.

Commands inherit your environment, and also get:

| Variable | Value |
|---|---|
| `KAVRYN_STATE_DIR` | A private folder for this run. `capture` can save there, and `undo` and `undo_check` can read from it. |
| `KAVRYN_RUN_ID` | The run's ID |
| `KAVRYN_ACTION` | The action's name |

## Checks

A check is a command that must exit with 0, or an HTTP request.

```toml
[[actions.deploy.check]]
name    = "the new version answers"
http    = "http://localhost:8000/version"
expect  = 200            # the default
contains = "v2"          # optional text in the reply
within  = "60s"          # keep retrying for this long
timeout = "10s"          # for each try

[[actions.deploy.check]]
name    = "smoke tests"
command = ["pytest", "-q", "tests/smoke"]
```

An exit code from `run` is not a check: it says what the command believes, not what happened. Good checks look at the result from outside, as a user would. A check that can't run counts as failed.

## Parameters

```toml
params.revision = { pattern = "[a-z0-9_]+", default = "head", description = "Alembic revision" }
```

The agent passes `--revision ab12`. The whole value must match `pattern`. A `{revision}` placeholder must be a whole argument, and can't choose the program. Values that start with `-` are refused unless you set `allow_leading_dash = true`.

## Capturing files

```toml
[actions.clean-uploads]
target  = "files:uploads"
capture = { files = ["uploads/**"] }
run     = ["python", "scripts/clean_uploads.py"]

[[actions.clean-uploads.check]]
name    = "every referenced upload exists"
command = ["python", "scripts/check_uploads.py"]
```

Kavryn copies the matching files before the run. If a check fails, it restores edited and deleted files, removes added ones, and compares hashes. Replaced files are kept in `.kavryn/runs/<id>/replaced`. If something else changed those files after the action finished, Kavryn stops and reports `NEEDS ATTENTION` rather than overwrite that work.

Paths must be inside the project. Links aren't supported, and the limit is 500 MB. Empty folders aren't recorded.

## Checking finished work

```toml
[done]
checks = [{ name = "tests", command = ["pytest", "-q"] }]
```

These run when the agent finishes, if files changed since the session started or since they last passed. A failure sends the agent back at most twice. After that you see "Not verified" with the reasons. If test files changed during the session, the result says so.

Kavryn notices changed files through git. If your agent changes things that git can't see, such as a database, an ignored folder or a remote service, add `always = true` under `[done]` to run the checks every time.

An action that was undone and hasn't worked since is also mentioned to the agent once, and then to you.

## How a run works

1. Block if the config isn't trusted, a parameter is wrong, a program is missing, or the target has an unsettled run.
2. Wait for a person if approval is needed. An approval covers one run with the same parameters and config, and lasts 15 minutes.
3. Capture. If this fails, stop: nothing has run.
4. Run, and end the whole process tree at the time limit.
5. Check. If everything passes, the result is `VERIFIED`.
6. Otherwise undo, then run the undo checks: `UNDONE` if they pass, `NEEDS ATTENTION` if not.

**After `UNDONE`, the agent can try again.** Kavryn shows what the failed step printed, says that another attempt is allowed, and lists the files that you approved, since a fix in one of those needs you. After three undone attempts in an hour, it tells the agent to stop and report to you.

**A failed or timed-out command may have half-worked, so Kavryn still undoes it.** Your undo must therefore be safe on a half-finished change, and safe to run twice. `kavryn drill <action>` performs the action and then forces an undo, so try it on something disposable.

Ctrl-C during a run also leads to the undo.

## Trust

`kavryn trust` approves the exact contents of `kavryn.toml`, plus any project file named directly in its commands. Change any of them and actions stop until you approve again. Approval is stored in your user config folder and applies to you on this computer, so each teammate approves for themselves.

Files that those scripts load are **not** covered.

In CI there is no one to ask. Review the config, then pin its fingerprint:

```sh
export KAVRYN_TRUST="$(cat .kavryn-fingerprint)"   # from: kavryn trust --print
```

Don't compute the fingerprint inside the CI job. That would approve whatever is there.

## When a run needs attention

```sh
kavryn status
kavryn show k-1a2b3c4d --output
kavryn recover k-1a2b3c4d --undo            # run the undo and check it
kavryn recover k-1a2b3c4d --mark-resolved   # you fixed it by hand
```

## What is stored

`.kavryn/` in your project holds the history, saved states, command output (up to 1 MB per step) and receipts. It ignores itself in git. **Saved states and output can contain private data.** Nothing is deleted automatically and nothing is sent anywhere.

Receipts hold parameters, check names and output hashes, but no command output and no environment values. Check one with `kavryn receipt verify <file>`.
