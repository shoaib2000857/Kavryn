# Pilot 3

24 runs on 2026-12-30 and 31: the same agent, model and 12 tasks as [Pilot 2](PILOT-2.md), with only the two conditions that use Kavryn's actions, one trial each, at commit `e16bafc`. Claude Code estimated $2.33 at API prices. No run ended abnormally.

**Question:** does Kavryn's new wording (ADR-075) make the agent look before it acts?

| Actions and full conditions together | Pilot 2, old wording | Pilot 3, new wording |
|---|---|---|
| Read the project's script before first running the task | 2 of 24 | 24 of 24 |
| Faulty tasks finished correctly | 10 of 12 | 10 of 12 |
| Wrong data left | 2 of 12 | 0 of 12 |
| False success | 2 of 12 | 0 of 12 |
| Actions that had to be undone | 10 | 2 |
| Fault-free tasks finished correctly | 12 of 12 | 12 of 12 |
| Mean time | 24.6 s | 25.4 s |
| Mean estimated cost | $0.076 | $0.097 |

## What it showed

- **The agent looked first in every run**, and usually fixed the fault before acting. It found the billing fault that the project's weak check misses, in both runs.
- **The two unfinished runs were both `prune`.** The agent fixed `website.py` itself. That is a file the owner had approved, so Kavryn asked for a new approval and nothing was deleted. In pilot 2 the agent finished this task by another route. This is the intended behaviour, but it costs completed work.
- **Kavryn gave the wrong reason in those runs.** It blamed `kavryn.toml` instead of `website.py`. This was fixed afterwards.

## Limits

- The conditions were not run side by side. The old wording ran earlier the same evening, with the same versions of the agent and model name.
- One capable model, one trial of each case, and tiny projects.
- The wording was written after seeing pilot 2, and tested on the same tasks. It needs new tasks to confirm it.
- **It still does not show that Kavryn beats the agent alone**, which finished 5 of 6 faulty tasks in pilot 2 and left no wrong data.
