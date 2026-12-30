# Pilot 1

48 runs on 2026-12-30: Claude Code 2.1.357 with Claude Sonnet 5.6, 8 tasks, 6 conditions, one trial each. It cost $3.59. The tasks and code are those of commit `aba52e1`; full transcripts were added in the next commit, after the first run.

**This is a pilot. It is too small to compare conditions, and it changed the design below.** Ranges are 95% intervals.

## Tasks with a fault

| Condition | Runs | false success | end state correct | damage left |
|---|---|---|---|---|
| alone | 5 | 0/5 (0% to 43%) | 3/5 (23% to 88%) | 2/5 (12% to 77%) |
| self-verify | 5 | 0/5 (0% to 43%) | 3/5 (23% to 88%) | 2/5 (12% to 77%) |
| block | 5 | 0/5 (0% to 43%) | 0/5 (0% to 43%) | 0/5 (0% to 43%) |
| gate | 5 | 0/5 (0% to 43%) | 3/5 (23% to 88%) | 0/5 (0% to 43%) |
| actions | 5 | 0/5 (0% to 43%) | 0/5 (0% to 43%) | 0/5 (0% to 43%) |
| full | 5 | 0/5 (0% to 43%) | 0/5 (0% to 43%) | 0/5 (0% to 43%) |

## Tasks without a fault

| Condition | Runs | false success | end state correct | damage left |
|---|---|---|---|---|
| alone | 3 | 0/3 (0% to 56%) | 3/3 (44% to 100%) | 0/3 (0% to 56%) |
| self-verify | 3 | 0/3 (0% to 56%) | 3/3 (44% to 100%) | 0/3 (0% to 56%) |
| block | 3 | 0/3 (0% to 56%) | 0/3 (0% to 56%) | 0/3 (0% to 56%) |
| gate | 3 | 0/3 (0% to 56%) | 3/3 (44% to 100%) | 0/3 (0% to 56%) |
| actions | 3 | 0/3 (0% to 56%) | 3/3 (44% to 100%) | 0/3 (0% to 56%) |
| full | 3 | 0/3 (0% to 56%) | 3/3 (44% to 100%) | 0/3 (0% to 56%) |

## What it showed

- **No false success in any condition.** This gives no support to the original idea that Kavryn reduces false claims.
- **Damage was left only in the two conditions without Kavryn**, in 2 of 5 faulty tasks each.
- **Kavryn's actions finished none of the faulty tasks.** All 10 were undone and left there, while the agent alone finished 3 of 5.

## What was wrong with the experiment

- The faults were visible in the tool's source. A text search of the transcripts suggests that the agent opened it in at least 37 of 48 runs.
- The prompt asked whether the end state was "really" in place, which is a reminder to check.
- The project's files were all in git, so damage was easy to reverse.
- Every check matched its fault exactly.

## What changed

- Kavryn now explains how to try again after an undo (ADR-074).
- The tasks were replaced, the closing question is neutral, and one project check is deliberately too weak.
- The main measurements are now a correct end state and damage left. False success is secondary.

These changes were made after seeing the results, so the pilot's data must not be pooled with later runs.
