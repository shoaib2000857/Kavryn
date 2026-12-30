# Kavryn: verified, undoable actions for coding agents

Date: 2026-12-30. Status: **approved by the owner on 2026-12-30.** Phase 0 results are in section 14.

Items marked **[call]** are the author's proposals, not decisions the owner has stated.

## 1. What this is

Coding agents run migrations, deploys and deletions, then report success. Sometimes the report is wrong, and undoing the damage falls to the user.

Kavryn lets a project declare its risky actions once, each with an independent check and an undo. When an agent performs one, Kavryn saves the state, runs it, checks the real result, and undoes it if the check fails. It also checks the work when the agent says it is done.

**Promise:** *If your agent says it worked, Kavryn checked. If it didn't work, Kavryn put it back or told you it couldn't.*

### Goals

1. A flagship open-source project with proper PyPI and npm releases.
2. A tool people actually use, working with the major agent harnesses. Claude Code and Codex come first.
3. A paper based on real measurements of that tool.

### Who it is for

Developers who let a coding agent touch things that matter: databases, deployments, infrastructure, bulk file changes. Second, people building their own agents in Python or JavaScript.

### Non-goals

- A general policy, identity or compliance platform. Microsoft's Agent Governance Toolkit covers that.
- A new agent loop or model provider.
- Undo for arbitrary shell commands.
- A security sandbox. Kavryn catches mistakes. It does not contain a malicious agent running as the same user.

### What would make this a failure even if it works

- Setup takes so long that nobody declares an action.
- It interrupts ordinary work, so people uninstall it.
- It says "verified" when the check proved nothing.
- The README or paper claims more than was measured.

## 2. Approaches considered

| Approach | How it works | Trade-off |
|---|---|---|
| A. Wrap the agent's command with hooks | Save state before the tool call; check and undo after it | No extra step for the agent. But the "after" hook can be missed on cancellation or a crash, and it behaves differently in each harness. |
| B. Silently rewrite the command | A hook swaps the command for a Kavryn one | Kavryn controls the whole run. But Claude Code evaluates permission rules against the *rewritten* input, so a user's own deny rule could stop matching. |
| **C. Block and redirect [call]** | A hook blocks the raw command and tells the agent to use `kavryn run <action>` | Costs one extra agent step. One process owns the whole run, the command stays visible to the user and their permission rules, and it works the same in every harness, in CI, or by hand. |

**Chosen: C.** It also preserves ADR-006 (no generic model shell). The project owner writes the command, and the agent only picks an action and supplies validated parameters.

The product direction itself, checking and undoing coding-agent actions, was approved by the owner on 2026-12-30.

## 3. What the user sees

### Setup

```text
$ pipx install kavryn
$ kavryn init
Found: Claude Code, Codex
Will add hooks to .claude/settings.json and .codex/hooks.json   [show diff] [y/N]
Created kavryn.toml with one commented example.
Next: declare an action, then run `kavryn trust`.
Codex: open /hooks and trust the Kavryn hooks, or they will be skipped.
```

`init` merges with existing settings, shows the change first, and can be reversed with `kavryn uninstall`.

### Declaring an action

```toml
version = 1

[actions.migrate]
summary = "Upgrade the staging database"
target  = "db:staging"
match   = ["alembic upgrade"]
capture = ["python", "ops/db.py", "dump"]
run     = ["alembic", "upgrade", "{revision}"]
undo    = ["python", "ops/db.py", "restore"]
timeout = "5m"
params.revision = { pattern = "^[a-z0-9_]+$", default = "head" }

[[actions.migrate.check]]
name    = "schema matches models"
command = ["alembic", "check"]

[[actions.migrate.check]]
name   = "app is healthy"
http   = "http://localhost:8000/health"
expect = 200
within = "60s"

[[actions.migrate.undo_check]]
name    = "restored data matches the dump"
command = ["python", "ops/db.py", "compare"]

[done]
checks = [{ name = "tests", command = ["pytest", "-q"] }]
```

### In a session

```text
Agent:  alembic upgrade head
Kavryn: Blocked. This is the declared action "migrate".
        Use: kavryn run migrate --revision head   (allow up to 12 minutes)
Agent:  kavryn run migrate --revision head

  saved     db:staging
  ran       alembic upgrade head              exit 0
  check     schema matches models             passed
  check     app is healthy                    FAILED (500 for 60s)
  undo      python ops/db.py restore          exit 0
  check     restored data matches the dump    passed

UNDONE. The migration was reversed. Receipt: k-7f3a
```

### The five results

| Result | Meaning | Exit code |
|---|---|---|
| **Verified** | It ran and every check passed | 0 |
| **Undone** | It failed or a check failed, and the undo was itself checked | 10 |
| **Needs attention** | The state is uncertain, or there is no working undo | 11 |
| **Blocked** | Nothing was run | 12 |
| **Waiting for approval** | Nothing was run; a human must approve | 13 |

These map onto the existing receipt dispositions: `committed`, `rolled_back`, `escalated` or `control_failure`, and `denied`. Waiting for approval is not final and produces no receipt.

### Commands

| Command | Who | Purpose |
|---|---|---|
| `init`, `uninstall`, `doctor` | human | Set up, remove, and test that hooks really fire |
| `trust` | human only | Approve the current config |
| `run <action>` | agent or human | Perform an action |
| `status`, `show <id>` | anyone | List runs; show a receipt |
| `approve <id>` | human only | Approve one waiting run |
| `recover <id> --undo` | agent or human | Undo an interrupted run |
| `recover <id> --mark-resolved` | human only | Confirm it was fixed by hand |
| `drill <action>` | human only | Run it, force a failure, and prove the undo works |
| `receipt verify <file>` | anyone | Check a receipt's signature |

`drill` matters because most undo procedures are never tried until they are needed. It names the target and asks for confirmation, because it really performs the action.

"Human only" means an interactive terminal prompt, plus the hooks blocking the agent from calling it. This prevents accidents. It is not proof against a hostile process running as the same user.

## 4. How a run works

1. **Load.** Read `kavryn.toml`. If it isn't trusted, block.
2. **Validate.** Check parameters against their declared patterns. Anything undeclared blocks.
3. **Lock.** Take the lock for `target`. If that target has an unresolved run, block.
4. **Approve.** Actions without an `undo` need human approval by default. `approval = "never"` or `"always"` overrides this. An approval covers one run with exactly those parameters and that config, and expires after 15 minutes **[call]**. The agent then repeats the same command to use it.
5. **Capture.** Save the current state. If this fails, block; nothing has run yet.
6. **Run.** Execute the command under a real timeout that ends the whole process tree.
7. **Check.** Run every check in new processes started by Kavryn.
8. **Settle.** All pass: Verified. Otherwise undo, then run `undo_check`.
9. **Receipt.** Sign and store the record.

Each stage is written to the journal *before* it starts.

### Rules

- **A failed, timed-out or crashed action may have half-worked.** Kavryn still runs the undo. This fixes a reproduced gap in the current runtime.
- **An undo must be safe to repeat and safe from a half-finished state.** The docs state this and `drill` exercises it.
- **An undo is never reported as successful without a passing `undo_check`.** Config with `undo` but no `undo_check` is rejected. The built-in file undo supplies its own.
- **A check that cannot run counts as failed.** The receipt separates "failed" from "could not run".
- **At least one check is required.** An exit code alone is not a check.
- **If Kavryn itself is killed**, the run stays unresolved, the target stays blocked, and `status` and the done gate both report it. `recover` first confirms that the original process has ended.

### Commands, parameters and output

- Commands are argument lists and never go through a shell. Each `{param}` fills one whole argument.
- Values starting with `-` are rejected unless the parameter allows them.
- On Windows, `.cmd` and `.bat` programs are resolved explicitly, and shell metacharacters in their parameters are rejected.
- Commands inherit the environment. Receipts record neither environment values nor command output, only output hashes.
- Output is kept locally, capped at 1 MB per stage. `record_output = false` turns that off.
- `capture`, `undo` and `undo_check` receive a private folder in `KAVRYN_STATE_DIR` for their data.

### Built-in file capture

`capture = { files = ["migrations/**"] }` snapshots those paths and restores them on undo, with hashes as the undo check. If something else changed a file after the action finished, Kavryn stops and reports Needs attention rather than overwriting it.

Bulk deletion is declared the same way: a delete command as `run`, with file capture covering the paths.

## 5. Harness integration

### Hooks

| Moment | Claude Code | Codex | What Kavryn does |
|---|---|---|---|
| Before a command | `PreToolUse` on `Bash` and `PowerShell` | `PreToolUse` on `Bash` | Block and redirect declared actions and human-only commands |
| Agent finishes | `Stop` | `Stop` | Run the done gate |

Every other command passes through untouched and is not logged.

**Matching.** `match` compares leading words in each part of a command line, split on `&&`, `||`, `;` and pipes. If a line can't be parsed but contains a matched program's name, it is blocked with an explanation. Scripts and indirect calls can evade this. The docs must call it a guardrail, which is also how Codex describes its own hooks.

**Known differences:**

- **Codex skips new or changed hooks until the user trusts them** in `/hooks`. `doctor` must detect that they aren't firing.
- **Hook failure.** Claude Code supports `onFailure: "block"` from v2.1.295, and Kavryn sets it. No equivalent was found in the Codex docs, so assume a crashed hook there lets the command through.
- **"Ask the user" from a hook** works in Claude Code but not in Codex. Kavryn uses its own approval step in both.

**Speed target [call]:** the pre-command hook adds under 150 ms at p95 on Linux and 300 ms on Windows. It runs on every shell command, so its code path avoids heavy imports.

### The done gate

When the agent finishes, Kavryn runs `[done]` checks and looks for unresolved runs.

- It is skipped if the working tree hasn't changed since the last pass, so questions and chat cost nothing. Projects without git always run it.
- It is skipped with a notice while Claude Code reports background tasks still running.
- On failure the agent is told what failed and continues, at most twice **[call]**. After that it may stop, and the user sees "Not verified" with the reasons.
- It does not judge the agent's prose. It reports what was checked.
- If test files changed during the session, the result says so, because an agent can make tests pass by editing them.

### Protecting the checks from the agent

An agent could weaken `kavryn.toml`. So `kavryn trust` stores a fingerprint of the config, plus any project files named directly in its commands, outside the project in the user's config folder. Any change blocks actions until a human trusts it again.

Trust belongs to one user on one machine, so a teammate who clones or pulls a changed config must trust it too. Without trust, declared commands stay blocked and the done gate reports "Not verified" instead of running unapproved checks.

Files those scripts load indirectly are not covered. The docs must say so.

### Where data lives

- Journal, snapshots and receipts: `.kavryn/` in the project, git-ignored. Sandboxed agents can usually write only inside the project.
- Trust records and the signing key: the user's config folder.

Because the project folder is writable by the agent, it could delete journal history. Signatures expose altered receipts, but not a wholly deleted history. This is the same limit as above: mistakes, not hostile processes.

### Other harnesses, after the first two

Gemini CLI and Cursor have similar hooks and get adapters next. `kavryn mcp` then exposes declared actions as tools for harnesses without usable hooks. Because `kavryn run` is an ordinary command, any agent can already call it; the adapters add the blocking.

## 6. Code structure

```text
kavryn/
  engine/      transaction states, coordinator, journal, receipts, locks
  config/      kavryn.toml loading, validation, trust
  exec/        process runner, timeouts, captures, checks
  harness/     claude_code, codex: hook input/output only
  cli/         commands
  sdk.py       Python API for custom agents
examples/cyber-defense/    the existing application
packages/npm/              JavaScript client
```

Each harness adapter only translates that harness's JSON to and from two questions: "may this command run?" and "may this session finish?" It holds no other logic, so a new harness is a small change.

### Kept from today

The transaction state machine, coordinator, SQLite journal, audit chain, output store and restart quarantine. Config is translated into the existing action, scope, adapter and verifier types, so there is one engine rather than two.

### Fixed in the engine

| Reproduced problem | Fix |
|---|---|
| Edited receipts still verify | Ed25519 signatures in a new receipt version |
| No undo after partial failure | Undo runs after any failure once execution has begun |
| Timeouts not enforced | The runner enforces them; a live clock replaces the single fixed `now` |
| Call budget overrun when run at once | Reserve budget atomically before running |
| Scope can differ from its recorded fingerprint | Compare them on every request and block on mismatch |
| Only a fixed list of action names is allowed | Risk comes from the trusted declaration; undeclared actions still block |
| Network use can't be declared | Allow it to be declared, labelled as declared and not enforced |

A signature shows that a receipt wasn't altered by someone without the key. The key is on the user's machine, so it doesn't prove that the machine's owner was honest.

### Existing decisions this changes

Approving this design approves these, each to be recorded in `DECISIONS.md`:

1. **ADR-006 is clarified.** Hooks may *read* shell commands to recognise declared actions. Kavryn still never executes a model-written command.
2. **ADR-068 is partly reversed [call].** The wheel stops installing the top-level `aegis` package and command from 0.2.0. An unrelated `aegis` project is on PyPI and the names can clash. Existing `aegis.*` records stay readable.
3. **ADR-017 and ADR-021 are replaced** by declared risk and declared network use.
4. **Cyber defense becomes an example** instead of the headline. Its code and integration tests stay and keep running in CI, but it no longer ships in the wheel.

## 7. Packages and releases

### Python: `kavryn` on PyPI

0.1.0 is already published, so the next release is 0.2.0. Python 3.11+ **[call]**. Dependencies: `pydantic` and `cryptography`.

The SDK offers the same guarantees for custom agents:

```python
@kavryn.action(
    target="crm:contacts",
    capture=read_contact,
    check=is_updated,
    undo=restore_contact,
    undo_check=is_restored,
)
def update_contact(contact_id: str, email: str): ...
```

A Python function can't be force-stopped safely. SDK timeouts therefore mark the run Needs attention, and the docs recommend command actions where a hard limit matters.

### JavaScript: `kavryn` on npm

A typed client that calls the installed `kavryn` program and reads its JSON output. It provides `run`, `status`, and offline receipt verification. It does not reimplement the engine, so the two can't drift apart. If the Python program is missing, it explains how to install it.

The npm name was free on 2026-12-30. That is not a reservation.

### Release process

- GitHub Actions publishes with short-lived trusted publishing, not stored tokens.
- Every release needs green CI on Linux, macOS and Windows, a clean-install test, a changelog and a git tag.
- The owner approves each publication and sets up the registry accounts.
- Plugin packages for Claude Code and Codex follow once direct hook setup is stable.

## 8. Testing

- **Engine:** every state change; kill the process at each stage and confirm the run is reported unresolved; concurrent runs on one target; every reproduced problem becomes a regression test first.
- **Undo:** partial failure, timeout, failing undo, failing undo check, and files changed by someone else.
- **Harness contracts:** recorded real hook input for each supported version, plus a scripted end-to-end session in each real harness before a release. The live sessions need accounts, so they run on demand, not in public CI.
- **Matching:** a table of command lines including chaining, quoting, PowerShell, and known evasions listed as expected misses.
- **Cyber-defense example:** its Docker tests keep running.

## 9. Phases

Each phase must meet its exit test before the next one starts.

### Phase 0: prove the risky assumptions

Throwaway experiments, not product code:

- Does `kavryn run` work inside Codex's sandbox, including network access and writing to `.kavryn/`?
- What happens to the process when each harness times out or cancels a command?
- After a block, do both agents reliably follow the redirect instead of working around it?

**Exit:** written answers. If agents often ignore the redirect, return to section 2 before building further.

### Phase 1: a trustworthy base

- Fix the seven engine problems.
- Diagnose the CI Docker failures. The leading theory is `pip install` running in a build with networking off, which only works when the layer is cached.
- Fix the Windows test failures and the type error.
- Move the code into the new structure.
- Correct the docs that say 0.1.0 is unpublished. Remove the session transcript from the repository; it will remain in git history unless the owner asks for a rewrite.

**Exit:** CI is green on all three systems and every reproduced problem has a passing regression test.

### Phase 2: Claude Code and Codex

Config, trust, `run`, captures, checks, recovery, hooks, done gate, `doctor` and `drill`.

**Exit:** the owner uses it on at least two real projects, with every drill passing and no unexplained Needs attention result. A new user goes from install to a first verified action in under 10 minutes **[call]**.

### Phase 3: public release

PyPI 0.2.0, the npm client, the Python SDK, a new README led by a short demo, and guides for migrations, deployments and file changes.

**Exit:** both packages install cleanly from the registries. At least five people outside the project try it, and their setup problems are fixed or listed **[call]**.

### Phase 4: more harnesses

Gemini CLI, Cursor, then `kavryn mcp`.

**Exit:** each passes the same contract tests and one live session.

### Phase 5: experiments and paper

Task design may start during Phase 2. Measured runs wait for a tagged release, so the results describe something people can install. Phase 5 doesn't depend on Phase 4.

## 10. The paper

**Question:** how often do real coding harnesses accept a wrong result as success, and how much do independent checks and undo reduce that, at what cost?

**Why it may be new.** Atomix, Cordon and Janus build transactional runtimes. EffectMatch compares outcomes with approvals. Other work studies completion claims in program repair and verification designs in harnesses. The gap to test is the combination: an installable tool, inside unmodified commercial harnesses, on tasks that change external state. A full literature review must confirm this before any novelty claim.

**Conditions**

1. Harness alone
2. Harness told to verify its own work
3. Blocking risky actions only
4. Done gate only
5. Checks and undo only
6. Full Kavryn

**Tasks.** Disposable containers with databases, services and files. Faults include half-finished actions, misleading success output, slow failures and lost responses. Reuse UndoBench tasks if its license and format allow.

**Measurements**

- Primary: the share of runs that end claiming success while the real state is wrong
- Final state correct; leftover damage; correct work wrongly undone
- Task completion, tokens, time and extra agent steps

**Keeping it honest**

- A separate hidden judge scores the final state. It never shares code with Kavryn's checks, or the tool would be grading itself.
- Checks are written from the task description before any runs are seen. Weaker checks are also tested, because real users write imperfect ones.
- The main measurement, exclusions and sample size are fixed after a small pilot and before the main runs.
- At least two models per harness where available, with repeated runs and confidence intervals.
- Null and negative results are reported, and tasks, logs and code are released where licenses allow.

**Target.** A preprint and a workshop first. A main conference only if the effect holds across harnesses and models. The current benchmark files are pilots and are not evidence for this question.

The owner approves a spending limit, based on pilot costs, before the main runs.

## 11. Risks

| Risk | Response |
|---|---|
| Harness makers build this in | Stay cross-harness and focus on external effects, which file checkpoints don't cover |
| Writing checks and undos is too much work | Ready-made recipes for common tools; measure setup time |
| Agents work around the redirect | Phase 0 tests it; say plainly that it is a guardrail |
| Weak checks create false confidence | Receipts list exactly what was checked, never just "safe" |
| Hook formats change | Small adapters, recorded inputs, `doctor` |
| A similar project moves faster | Release the two-harness version before adding breadth |

## 12. Left to the builder

Internal class names, journal migration details, console styling, the exact receipt fields, recipe contents and the test framework layout.

## 13. Needed from the owner later

None of these block Phases 0 or 1.

1. A private contact for security reports, before Phase 3.
2. PyPI and npm publishing access, in Phase 3.
3. An experiment budget, authors and a target venue, in Phase 5.

## 14. Phase 0 results

Small live trials on Windows with Claude Code 2.1.357 and Codex 0.180.0. They show feasibility, not rates.

| Question | Result |
|---|---|
| Do agents follow the redirect? | Codex did in 2 of 2. Claude Code refused in 2 of 2 when it saw only the block message, because the redirect looked like a way around a guard. It complied in 1 of 1 once a session-start message explained that the owner wants it. |
| Does `kavryn run` work in Codex's sandbox? | Writing `.kavryn/` and reading the home folder work. Network access is blocked. |
| What happens at the harness's own timeout? | Claude Code moved the command to the background and it finished. Codex interrupted it partway. |

Changes made because of this:

1. A **session-start hook** lists the declared actions. The design had only two hooks.
2. The redirect says that this is the owner's approved route and not a workaround.
3. An action that needs the network is **blocked before it starts** inside Codex's sandbox, instead of failing its check and being undone for the wrong reason.
4. The redirect says how long to allow.
