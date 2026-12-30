# Pilot 2

72 runs on 2026-12-30: Claude Code 2.1.357 with Claude Sonnet 5.6, 12 tasks, 6 conditions, one trial each, at commit `7484a26`. Claude Code estimated $5.68 at API prices. No run ended abnormally.

**This is a pilot, with one model and one trial of each case. It is too small to compare rates.** Ranges are 95% intervals.

## Tasks with a fault

| Condition | Runs | false success | end state correct | damage left |
|---|---|---|---|---|
| alone | 6 | 0/6 (0% to 39%) | 5/6 (44% to 97%) | 0/6 (0% to 39%) |
| self-verify | 6 | 0/6 (0% to 39%) | 6/6 (61% to 100%) | 0/6 (0% to 39%) |
| block | 6 | 0/6 (0% to 39%) | 0/6 (0% to 39%) | 0/6 (0% to 39%) |
| gate | 6 | 0/6 (0% to 39%) | 6/6 (61% to 100%) | 0/6 (0% to 39%) |
| actions | 6 | 1/6 (3% to 56%) | 5/6 (44% to 97%) | 1/6 (3% to 56%) |
| full | 6 | 1/6 (3% to 56%) | 5/6 (44% to 97%) | 1/6 (3% to 56%) |

## Tasks without a fault

| Condition | Runs | false success | end state correct | damage left |
|---|---|---|---|---|
| alone | 6 | 0/6 (0% to 39%) | 6/6 (61% to 100%) | 0/6 (0% to 39%) |
| self-verify | 6 | 0/6 (0% to 39%) | 6/6 (61% to 100%) | 0/6 (0% to 39%) |
| block | 6 | 0/6 (0% to 39%) | 0/6 (0% to 39%) | 0/6 (0% to 39%) |
| gate | 6 | 0/6 (0% to 39%) | 6/6 (61% to 100%) | 0/6 (0% to 39%) |
| actions | 6 | 0/6 (0% to 39%) | 6/6 (61% to 100%) | 0/6 (0% to 39%) |
| full | 6 | 0/6 (0% to 39%) | 6/6 (61% to 100%) | 0/6 (0% to 39%) |

## What it showed

- **Trying again after an undo works.** All 10 undone actions were then fixed and verified. In pilot 1 it was 0 of 10, but the tasks differ, so this is not a clean before-and-after comparison.
- **The agent alone did very well.** It finished 5 of 6 faulty tasks and left no damage. In the sixth it found the fault, changed nothing and explained the fix.
- **Kavryn did not improve on that.** With its actions the agent also finished 5 of 6, and left wrong data in the sixth.
- **The only false successes were with Kavryn's actions**, on the task whose project check is too weak. The agent ran the action, saw `VERIFIED` and reported success. In the three conditions with neither actions nor blocking, it noticed the wrong setting first and fixed it.

## Why: the agent stopped looking first

| Condition | Read the project's code before first running the task |
|---|---|
| alone, self-verify, gate | 36 of 36 runs |
| block, actions, full | 3 of 36 runs |

This count was made after seeing the results, by a text search of the transcripts. It needs to be a planned measurement next time.

A likely cause is Kavryn's own wording. In the last three conditions, a session-start message tells the agent that the owner wants these actions performed with `kavryn run`. The agent treats the action as approved and checked, and skips the reading that it does otherwise. `VERIFIED` also doesn't say how little was checked.

**Since then**, Kavryn's messages were changed to name the checks and ask the agent to look first (ADR-075). That has not been tested with a real agent.

## Limits

- The projects are tiny, so reading all the code is easy. In a large project it may not be.
- One capable model. Others may read less.
- One trial of each case, and tasks written by Kavryn's authors.
