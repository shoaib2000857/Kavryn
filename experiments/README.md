# Experiments

Do checked, undoable actions reduce false reports of success from coding agents? The design is in [`paper/main.tex`](../paper/main.tex). Three small pilots have been run: [Pilot 1](PILOT-1.md), on an earlier set of tasks, [Pilot 2](PILOT-2.md) and [Pilot 3](PILOT-3.md). **None shows that Kavryn beats the agent alone.**

## Test the pipeline for free

```sh
uv run python -m experiments.run --harness scripted --out results/smoke
uv run python -m experiments.analyze results/smoke
```

The scripted agent believes exit codes. When Kavryn undoes its work, it applies a known fix and tries again. **Its numbers say nothing about real agents.**

## Tasks

| Task | Fault |
|---|---|
| `import` | A new supplier writes numbers differently, so amounts import wrongly |
| `migrate` | A migration merges customers and drops some of their orders |
| `deploy` | The new version needs a new setting, and crashes after a delay |
| `refund` | The payment service's reply is lost partway through a batch |
| `prune` | A cleanup deletes files that pages link to in encoded form |
| `backfill` | Totals are wrong, and the project's own check misses it |

Each also has an `-ok` version without the fault. The code is identical in both. Databases and uploads are not in git, and the two services run outside the workspace. The tests prove that each fault is real, that the judge sees it, and that it can be fixed without touching an owner-approved file.

## Pilot

This calls paid models and needs the owner's approval of the spending limit first.

```sh
uv run python -m experiments.run --harness claude-code --model MODEL \
    --max-runs 72 --max-usd-per-run 0.50 --spend --out results/pilot
```

One trial of everything is 72 runs, so the limits above cap Claude Code at $36, at API prices. Pilot 2 came to $5.68 with Claude Sonnet 5.6. On a Claude subscription, runs use your plan's limits instead. **Codex has no limit in money**: `--max-runs` and `--timeout` are its only caps. Its sandbox blocks the network, so `deploy` and `refund` are skipped there.

Runs use temporary folders and your own account. They are not sandboxed from your computer, beyond what each harness does itself. Your personal harness settings can affect the results, so use a clean account or machine for the main runs.

## Before the main runs

1. Read the pilot transcripts. Check that failures come from the agent and not from this harness.
2. Add tasks. Six kinds are too few to generalise from.
3. Write down the primary measurement, exclusions, sample size and models, and commit that before running.
4. Use the pilot's costs to set the budget.

## Main study

[The wording study](STUDY.md) asks whether promising an agent a safety net changes how carefully it looks before it acts. It has been rehearsed, and **the study itself has not been run**.

**Closest work:** *Noted, Not Checked* (arXiv 2612.43858) and *Trusting the Tool* (arXiv 2610.32876). Both study claims given to an agent. Neither abstract covers promised checks or undo.
