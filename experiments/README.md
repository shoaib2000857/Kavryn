# Experiments

Do checked, undoable actions reduce false reports of success from coding agents? The design is in [`paper/main.tex`](../paper/main.tex). **No real agent has been measured yet.**

## Test the pipeline for free

```sh
uv run python -m experiments.run --harness scripted --out results/smoke
uv run python -m experiments.analyze results/smoke
```

The scripted agent simply believes exit codes. Its numbers say nothing about real agents.

## Pilot

This calls paid models and needs the owner's approval of the spending limit first.

```sh
uv run python -m experiments.run --harness claude-code --model MODEL \
    --max-runs 48 --max-usd-per-run 0.50 --spend --out results/pilot
```

One trial of everything is 48 runs, so the limits above cap Claude Code at about $24. **Codex has no limit in money**: `--max-runs` and `--timeout` are its only caps.

Runs use temporary folders and your own account. They are not sandboxed from your computer, beyond what each harness does itself. Your personal harness settings can affect the results, so use a clean account or machine for the main runs.

## Before the main runs

1. Read the pilot transcripts. Check that failures come from the agent and not from this harness.
2. Add tasks. Eight are too few to generalise from.
3. Write down the primary measurement, exclusions, sample size and models, and commit that before running.
4. Use the pilot's costs to set the budget.
