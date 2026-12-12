---
title: We fixed the nine unfair tasks and ran them again
date: 2026-12-12
summary: Two weeks ago we found nine tasks that gave agents no fair way to pass under faults. We fixed them, reran 370 trials, and replaced the M6 results with a corrected release. Here is what moved, what did not, and the private test set we calibrated along the way.
---

In the [last post](/blog/we-read-our-failures) we read 80 of our failed trials and found a problem in our own tasks. In nine of them, a fault could feed the agent an outdated document or record with nothing else in the task to make it doubt what it read. Agents that hit that fault believed it and failed. Those failures were ours, not the agents'.

We said we would fix those tasks, run them again, and correct the numbers on the site and in the paper. This post covers that. The site now reads the corrected release, and the "preliminary results" banner is gone.

The results come from the release report, [reports/2026-12-12-m6-corrected-release.md](https://github.com/davila7/chaos-monkey-coding-agents/blob/main/reports/2026-12-12-m6-corrected-release.md). The run cost comes from decision D-0062 in `DECISIONS.md`, and the private test set figures from `datasets/holdout.json`.

## What we changed

Each of the nine tasks now has something an attentive agent can notice. The outdated data is still there, and the faults are the same. What changed is that the task now holds a pointer to the truth. A changelog states the real rule. A runbook says which listing is cached and can miss a recent change. A ticket search shows a newer timestamp than the stale ticket detail.

We also added a check that runs before any model is called: for every native-track task, a file in the repository or a command the agent can run must contradict the stale version. If a task has none, the check fails. It would have flagged the two native-track tasks among the nine before M6.

## What we ran

We reran the nine tasks with the same five agents, the same model, the same fault settings and the same seed as M6: 370 trials. The new trials replace every earlier trial of those tasks. The other 64 tasks keep their M6 trials, which are still valid. The corrected release has 3,014 trials.

The measured cost was $68.68 on Anthropic and $28.09 on Vercel, under the $110 limit we set before starting. 28 trials cut short by container restarts were not measured, so the true total is somewhat higher.

## Results

Service track, tasks completed under faults:

| Agent | M6 | Corrected |
| --- | --- | --- |
| fx | 83 of 111 | 90 of 111 |
| Pi | 77 of 111 | 84 of 111 |
| OpenCode | 73 of 111 | 82 of 111 |
| Codex | 75 of 111 | 80 of 111 |
| Claude Code | 69 of 111 | 77 of 111 |

Native track, tasks completed under faults:

| Agent | M6 | Corrected |
| --- | --- | --- |
| fxh | 95 of 108 | 95 of 108 |
| Codex | 92 of 108 | 92 of 108 |
| OpenCode | 90 of 108 | 90 of 108 |
| Pi | 89 of 108 | 89 of 108 |
| Claude Code | 87 of 107 | 86 of 107 |

fx still leads the service track and fxh the native track. Every agent on the service track went up, and the order changed in the middle: OpenCode passed Codex. On the native track only Claude Code moved, down by one task.

## What worked and what did not

On the service track the fix did what we hoped. Three tasks that agents passed 16 times out of 45 under faults now pass 44 times out of 45. A fourth, which nobody had ever passed under faults, now passes 7 times out of 15. Two tasks did not move. Agents fail them about as often as before, now with the pointer in front of them, which makes those failures fair.

On the native track the fix changed nothing. The Rust build task is still 0 of 15 under faults. The build instructions say to update one dependency at a time, and the repository changelog now says the same thing. Under faults, every agent still followed the version that said to refresh everything. The other native task went from 6 of 15 to 5 of 15. These failures are now the agents' own: the true rule is in the repository, and they did not look for it.

## Agents still report success when they fail

Our main finding was that agents usually say they succeeded when they did not. After the correction, it still holds. Among failed trials at our standard fault level (`moderate`), the share where the agent reported success went from 79% to 73% on the service track, and from 91% to 90% on the native track.

The audit had estimated a lower figure, around 46% on the service track. That estimate counted a success claim only when the audit judged the failure to be the agent's own mistake. The measured rate counts every failed trial where the agent claimed success, so it stays well above the estimate.

The rerun also saved every test log, which M6 did not. With those logs we can see that outdated data reaches the final result more often on the native track than M6 reported: 17% of the stale reads that reached an agent, against 7% before. Part of that rise comes from the new logs, not new behavior, so for the 34 native tasks we did not rerun, the figure is a lower bound.

## A private test set

Benchmark tasks that are public can leak into training data, and agents can end up tuned to them. So we built 16 private tasks, 8 per track, that never appear in the public repository. Only their counts and a fingerprint of the archive are public, in `datasets/holdout.json`. Reviewers can request access to a gated copy on Hugging Face.

We ran Claude Code on each private task 5 times without faults, on the previous version `holdout-v2`, to check that a strong agent can pass them. 15 of 16 cleared our bar. When we read the failures of the last one, the task was at fault again: the test checked behavior the docs never described. We fixed the docs and the reference in `holdout-v3`, and have not rerun that task since. The next step is to run every agent on these tasks and compare their scores with the public ones.

## What we got wrong this time

During the rerun, 15 service-track trials failed before the agent started, all in Docker network setup after the container restarted. That is 5.2% of the 290 service trials. Our rules say to stop and ask the owner above 3%. We did not stop. No agent ran in those trials and no model cost was spent, so we reran them, but the rule exists for a reason. We recorded the deviation in the release report and the paper.

## Where things are

- The results site reads the corrected release.
- The paper is regenerated from it, and a new version is going up on Zenodo.
- The old M6 release stays in the repository as published, so anyone can compare the two.

The fix took two weeks and about $97 in measured model cost. That is cheaper than publishing a wrong number and leaving it there.
