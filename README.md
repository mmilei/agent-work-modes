# agent-work-modes

> **Legacy.** Built in October 2026, used through November, last changed in December. It still installs and runs, but
> we no longer work this way. This is the story of why we built it, why we left it and what stayed with us.

[![The catalog: diagrams, decision tree, autonomy map](docs/preview.png)](https://mmilei.github.io/agent-work-modes/)

**[See the catalog](https://mmilei.github.io/agent-work-modes/)** ·
**[See the loop board](https://mmilei.github.io/agent-work-modes/board/)** ·
**[Install and reference](REFERENCE.md)**

## It started with a bill

In early October 2026 we left a coding agent running in a loop for four days. It ate most of a week's quota. When we
opened the transcripts, 99% of the tokens were the agent reading its own conversation again.

The loop was the wrong way to run that task, and nothing had told us. There was plenty of good advice around, spread
over engineering posts, product posts and two sets of docs, but none of it answered the question we had every
morning: **how should the agent attack this one?**

## So we drew every way of working

We read the sources and pulled out each form they describe: a plain conversation, a `/goal`, a Stop hook that holds
the turn until the tests pass, subagents, a workflow, a loop with a fresh session per round. We drew them, scored them
on the same six axes and turned the result into a Claude Code plugin. You described the task, it suggested two or
three forms, and it set up the one you picked.

Version 0.1.0 was ready on October 31. Through November it ran overnight loops on a game project, and on November 10 it
ran one on itself: 25 items over 163 sessions, which built its own evals, its benchmark and most of its live board.

## Then we measured ourselves

That same loop hit the plan's usage limit twice. So we pointed the cost report at our own work, two weeks of it, and
found that **41% of what the loops cost went to the session directing them**. We had built a good way to choose a
method, and the machinery around the method had become the expensive part.

By then we were maintaining a loop driver, a board, a chat to talk to the board and a cost tracker. All of it was
there to send work to agents and watch them, and other people were building that full time.

## Where we went

On November 19 we moved the orchestration to [T3 Code](https://github.com/pingdotgg/t3code), an open source app that
runs Claude Code, Codex and other agents from one place. The way we work got simpler with it:

| | Before: choose a method | Now: write a good brief |
|---|---|---|
| **Start** | Pick one of the forms for the task | State the goal, the check and the limits |
| **Setup** | Loop driver, state files, gate, board | None: a fresh session per task |
| **Who works** | An agent steers, others execute | One agent, start to finish |
| **Review** | A judge in every round | A second agent, only for data, sync or keys |
| **Done** | The loop runs out of items | The check passes |

### Our own version of T3 Code

We run a fork, and it is public: **[mmilei/t3code](https://github.com/mmilei/t3code)**. We keep it close to upstream
and change only what we need:

- **No telemetry.** Upstream sends usage analytics unless you turn them off. On our machine we want the agent
  providers' own traffic and nothing else, so in the fork it is off by default and has no destination.
- **An Agents tab.** When one thread launches several agents, we want to see all of them at once: who is working, who is
  waiting for us and how many tokens each one used. It is what we missed most from our own board.
- **Longer idle sessions.** An agent stays alive for an hour between messages instead of two minutes.

It is an unofficial build, not affiliated with T3 Tools. The [fork's README](https://github.com/mmilei/t3code#readme)
lists every change.

## What is still worth taking from here

| Piece | What it is good for |
|---|---|
| [`session-cost.py`](skills/agent-work-modes/scripts/session-cost.py) | What each agent session cost, by role and by feature. We still use it. |
| [`stop-gate.py`](skills/agent-work-modes/scripts/stop-gate.py) | A Stop hook that holds the turn until a check passes, and gives up after three tries. |
| [`evals/`](evals) | Testing whether a skill fires when it should and recommends sensibly (39 of 39 in its last run). |
| [`reference/why.md`](skills/agent-work-modes/reference/why.md) | Why each form works and where it breaks. |

## What we learned

1. **Re-reading is the bill.** Every tool call sends the whole session again. Across 245 sessions in five days, only
   about 15% of the weighted token volume was the agent's own output.
2. **Steering costs as much as you let it.** After the move, a 14-hour run with 42 delegated tasks spent 9.5% on the
   session in charge, against that 41%. The runs were different, so read it as a direction and not a benchmark.
3. **A fresh session is not free.** Ours started at about 50k tokens before doing anything. Dropping the tools, skills
   and instructions a worker never used took that to about 17k.
4. **"Done" has to come from outside the model.** A command that can fail beats an agent saying it finished. It still
   only proves what it measures: one loop closed 25 of 26 items as verified and the result looked awful.
5. **Build the tool to understand the problem, then be ready to drop it.** Drawing and scoring every form taught us
   when each one breaks. Once we knew that, stopping to choose before each task was one more step, and a clear brief did
   the job.

## License

MIT
