# agent-work-modes

> **Legacy.** Built in October 2026, used through November, last changed in December. It still installs and runs, but
> we no longer work this way and it gets no new features. This page is about why we built it, what replaced it and
> what we kept.

A Claude Code plugin for the question that comes before the work: **how should the agent attack this task?** It
compared the ways of running a coding agent (a conversation, a `/goal`, a Stop-hook gate, subagents, a workflow, a
long loop), recommended two or three for the task at hand, and set up the one you picked.

[![The catalog: diagrams, decision tree, autonomy map](docs/preview.png)](https://mmilei.github.io/agent-work-modes/)

**[See the catalog](https://mmilei.github.io/agent-work-modes/)** ·
**[See the loop board](https://mmilei.github.io/agent-work-modes/board/)** ·
**[Install and reference](REFERENCE.md)**

## Why we built it

The advice on running coding agents was good and scattered: engineering posts, product posts, two sets of docs. None
of it said what to do with the task in front of you, and a wrong pick was expensive in a way you only noticed
afterwards. So we read the sources, drew every form, scored them all on the same six axes and turned the result into
a skill that asks about your task before it recommends anything.

## When we used it

| When | What happened |
|---|---|
| October 2026 | A private skill that picked a work mode grows into this plugin. v0.1.0 on October 31. |
| Early November | Public release. Overnight loops on a game project, one fresh session per round, become its main use. |
| November 10 | The plugin improves itself: a 25-item loop builds the evals, the benchmark and the live board. |
| November 19 | The orchestration moves to T3 Code. The plugin stays as the method, no longer as the machinery. |
| December 13 | Last change: per-role cost reports in `session-cost.py`. |

## What we moved to

```mermaid
flowchart LR
  subgraph before["Before: choose a method"]
    direction TB
    A[Task] --> B{Which form?}
    B --> C[Set up loop, state files, gate, board]
    C --> D[An agent steers the run]
  end
  subgraph after["Now: write a good brief"]
    direction TB
    E[Task] --> F[Brief: goal, check, limits]
    F --> G[One agent, fresh context]
    G --> H{Touches data, sync or keys?}
    H -- yes --> I[A second agent reviews]
    H -- no --> J[Done when the check passes]
    I --> J
  end
  before ~~~ after
```

Two things changed:

- **The machinery became a product feature.** Sending work to Claude or Codex, approving it and watching it run was
  what our loop driver and board did. [T3 Code](https://t3.codes) does that now, and we stopped maintaining our own.
- **The choice mostly went away.** One default covers most tasks: one agent, one bounded piece of work, a check it
  cannot talk its way past. An expensive model plans, a cheaper one executes, and a long job is split into short
  sessions with a handoff between them.

## What we learned

1. **Re-reading is the bill.** Every tool call sends the whole session again. Across 245 sessions in five days, only
   about 15% of the weighted token volume was the agent's own output; the rest was context being cached and read back.
2. **Steering costs as much as you let it.** In two weeks of loops, 41% of their cost went to the session directing
   them. In a later 14-hour run with 42 delegated tasks it was 9.5%. The runs were different, so read it as a
   direction and not a benchmark.
3. **A fresh session is not free.** Ours started at about 50k tokens before doing anything. Dropping the tools, skills
   and instructions a worker never used took that to about 17k.
4. **"Done" has to come from outside the model.** A command that can fail beats an agent saying it finished. And it
   only proves what it measures: one loop closed 25 of 26 items as verified and the result looked awful.
5. **A catalog is a good way to learn and a slow way to work.** Drawing and scoring every form taught us when each one
   breaks. After that, stopping to choose before each task was one more step.

## What is still worth taking

| Piece | What it is good for |
|---|---|
| [`session-cost.py`](skills/agent-work-modes/scripts/session-cost.py) | What each agent session cost, by role and by feature. We still use it. |
| [`stop-gate.py`](skills/agent-work-modes/scripts/stop-gate.py) | A Stop hook that holds the turn until a check passes, and gives up after three tries. |
| [`evals/`](evals) | Testing whether a skill fires when it should and recommends sensibly (39 of 39 in its last run). |
| [`reference/why.md`](skills/agent-work-modes/reference/why.md) | Why each form works and where it breaks. |

The sources, the scores and the full setup are in [REFERENCE.md](REFERENCE.md).

## License

MIT
