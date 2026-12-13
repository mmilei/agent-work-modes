"""What each session cost, grouped by the form that ran it: loop rounds, interactive sessions, subagents.

    python session-cost.py [--since YYYYMMDD] [--project <text>] [--json <ccusage session --json output>] [--out DIR]

--workers adds a table with one row per session (calls, startup/average/peak context, title) and a FLAGS column:
BASE (startup context over 40k), LONG (over 60 calls), PEAK (peak over 150k), MODEL (opus/fable doing mostly git).
`compact` counts context compactions; `lookups` counts tool calls spent finding context (ToolSearch, or a Read/shell
call that names a file matching --context-files): a worker that starts too lean shows up there. Antigravity sessions
get their own table, read from T3 Code's usage cache (--agy-cache; skipped when missing): no cost, no title, and no
project, so --project does not filter them.
--roles groups sessions titled "Role · feature": medians per role, and sessions and rounds per feature. The feature
is the title up to the first , : ( or second ·, without a trailing v2/v3; one that extends another of two or more
words joins it. Rounds = the most sessions one role needed, or the highest vN. Heuristic: name follow-ups the same.
--window FROM TO keeps sessions that started between two UTC times, e.g. 2026-11-13T04:07 2026-11-13T18:11.
--out writes DIR/sessions.json, every KPI per session (mode, tokens by kind, cost, startup and peak context, cache
rewrites, agent calls, project, start time), to keep for later reports. No model call, no network beyond ccusage.
The live Usage & Spend dashboard lives in loop-status.py.

Runs a pinned ccusage release through npx (or reads a saved output), joins every session with its transcript under
~/.claude/projects, and prints one row per session plus totals per group. Sessions whose first prompt is the same
(the rounds of one fresh-session loop) form one group; Agent/Task calls and subagent transcripts are counted per
session. `ctx` is the context of the session's first and largest model call (the startup load is re-read on every
step; a resumed session starts at its resume point); `rewrites` counts calls that wrote most of the context to cache
again after at least 5 minutes without calls, the sign of an expired cache.
Each session also gets a work mode, deduced from what it did, not from a label (first match wins): a board chat reply
(headless, the replier's prompt) and a session that used Monitor or SendMessage count as steering a loop; any other
headless `claude -p` session is a fresh-loop round; ScheduleWakeup or a `/loop` prompt is a loop in session; then
workflow, conversation + subagents, conversation. Per mode: tokens processed per output token (the context re-read
on every step shows up here) and the share of the spend.
Costs are API-price estimates, not actual charges or subscription-quota percentages.
Prompt-based grouping is heuristic; use session IDs and the run's usage log for exact attribution.
"""
import argparse
import json
import re
import shutil
import statistics
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

CCUSAGE = "ccusage@20.0.37"  # pinned release
BUILD = re.compile(r"godot|dotnet|pytest|npm|make\b|gate|\.ps1|\.sh\b|python", re.I)  # a build/test command
BASE_MAX, CALLS_MAX, PEAK_MAX = 40000, 60, 150000  # per-worker ceilings behind the FLAGS column
CONTEXT_FILES = r"(AGENTS|CLAUDE)\.md"


def first_prompt_and_tools(f, context_files):
    """First prompt, Agent calls, start time, context per model call (startup, peak, cache rewrites), work mode."""
    prompt, agents, start, ctx, rewrites, seen, last = "", 0, "", [], 0, set(), None
    headless, tools, processed, written = False, set(), 0, 0
    title, shell = "", [0, 0, 0]  # T3 title; Bash commands: all, with git, build/test
    compactions, lookups = 0, set()
    for line in f.open(encoding="utf-8", errors="replace"):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        start = start or e.get("timestamp", "")
        headless = headless or e.get("entrypoint") == "sdk-cli"
        msg = e.get("message") or {}
        if e.get("type") == "user" and not prompt and not e.get("isMeta") and not e.get("toolUseResult") \
                and not e.get("isCompactSummary"):
            c = msg.get("content")
            words = c if isinstance(c, str) else " ".join(x.get("text", "") for x in c or [] if isinstance(x, dict))
            words = " ".join(words.split())
            if words and not words.startswith("<"):
                prompt = words
        compactions += e.get("subtype") == "compact_boundary"
        if e.get("type") == "custom-title":
            title = e.get("customTitle") or title  # renamed sessions log it again: the last one wins
        if e.get("type") == "assistant":
            used = [c.get("name") for c in msg.get("content") or [] if isinstance(c, dict) and c.get("type") == "tool_use"]
            agents += sum(1 for n in used if n in ("Agent", "Task"))
            tools.update(used)
            for c in msg.get("content") or []:
                if not isinstance(c, dict) or c.get("type") != "tool_use":
                    continue
                args = c.get("input") or {}
                target = args.get("command") or args.get("file_path") or ""
                if c.get("name") == "ToolSearch" or c.get("name") in ("Read", "Bash", "PowerShell") \
                        and re.search(context_files, target):
                    lookups.add(c.get("id"))
                if c.get("name") in ("Bash", "PowerShell"):
                    cmd = args.get("command") or ""
                    shell[0] += 1
                    shell[1] += bool(re.search(r"\bgit\b", cmd))
                    shell[2] += bool(BUILD.search(cmd))
            u, key = msg.get("usage"), (msg.get("id"), e.get("requestId"))
            if u and key not in seen:  # one model call is logged once per content block
                seen.add(key)
                write = u.get("cache_creation_input_tokens") or 0
                total = (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0) + write
                if not total:  # synthetic or error entries carry no context
                    continue
                now = datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00")) if e.get("timestamp") else None
                paused = bool(last and now and (now - last).total_seconds() >= 300)  # the shortest cache lifetime
                rewrites += bool(ctx and paused and total > 20000 and write * 2 > total)  # whole context written again
                ctx.append(total)
                processed += total + (u.get("output_tokens") or 0)
                written += u.get("output_tokens") or 0
                last = now or last
    prompt = " ".join(prompt.split())
    return (prompt[:70], agents, start, (ctx[0] if ctx else 0), max(ctx, default=0), rewrites,
            mode(prompt, headless, tools), processed, written, len(ctx), sum(ctx) // max(len(ctx), 1), title, shell,
            compactions, len(lookups))


REPLY_PROMPT_START = "You answer the chat of a running agent loop"  # loop-status.py --reply


def flags(base, calls, peak, models, shell):
    """Ceilings a worker should stay under; shell = (Bash commands, with git, build/test)."""
    out = [name for name, hit in (("BASE", base > BASE_MAX), ("LONG", calls > CALLS_MAX), ("PEAK", peak > PEAK_MAX)) if hit]
    if re.search("opus|fable", models) and shell[0] and shell[1] > 0.8 * shell[0] and not shell[2]:
        out.append("MODEL")  # a top model spent on git work
    return " ".join(out)


def mode(prompt, headless, tools):
    if headless and prompt.startswith(REPLY_PROMPT_START) or tools & {"Monitor", "SendMessage"}:
        return "steering a loop"
    if headless:
        return "fresh-loop round"
    if "ScheduleWakeup" in tools or prompt.startswith("/loop"):
        return "loop in session"
    if "Workflow" in tools:
        return "workflow"
    return "conversation + subagents" if tools & {"Agent", "Task"} else "conversation"


def antigravity(cache, since):
    """One row per Antigravity session with a call since that day, from T3 Code's internal usage cache (version 1)."""
    if not cache.is_file():
        return []
    try:
        data = json.loads(cache.read_text(encoding="utf-8"))
        if data["version"] != 1:
            raise ValueError(f"version {data['version']}")
        rows = []
        for path, db in data["databases"].items():
            calls = {}
            for c in db.get("c") or []:  # [ms, model, session, input, cache read, cache write, output, .., dedupe key, ..]
                calls.setdefault(c[8] or id(c), c)  # each call is listed about three times; the first has its real time
            calls = sorted(calls.values(), key=lambda c: c[0])
            if not calls or datetime.fromtimestamp(calls[-1][0] / 1000, timezone.utc).strftime("%Y%m%d") < since:
                continue
            ctx = [sum(c[3:6]) for c in calls]
            models = "+".join(sorted({data["strings"][c[1]] for c in calls} - {""}))
            rows.append({"utc": datetime.fromtimestamp(calls[0][0] / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                         "session": re.split(r"[\\/]", path)[-1].removesuffix(".db"), "models": models, "calls": len(calls),
                         "ctx_base": ctx[0], "ctx_avg": sum(ctx) // len(ctx), "ctx_peak": max(ctx),
                         "flags": flags(ctx[0], len(calls), max(ctx), models, (0, 0, 0))})
        return sorted(rows, key=lambda r: r["utc"])
    except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
        print(f"session-cost: Antigravity cache skipped, unknown format ({exc})", file=sys.stderr)
        return []


def by_role(rows):
    """Print medians per role and rounds per feature for sessions titled "Role · feature"."""
    roles, names = defaultdict(list), {}
    for r in rows:
        role, sep, rest = r["title"].partition(" · ")
        if sep:
            roles[role].append(r)
            name = re.split(r"[,:(]| · ", rest)[0].strip().lower()
            names[r["session"]] = re.sub(r"\s+v\d+$", "", name)
    features, known = defaultdict(list), set(names.values())
    for role, members in roles.items():
        for r in members:
            name = names[r["session"]]
            base = [k for k in known if " " in k and name.startswith(k + " ")]
            features[min(base, key=len, default=name)].append((role, r))

    def median(members, key):
        return statistics.median(r[key] for r in members)

    print("\nper role (medians)")
    for role, m in sorted(roles.items(), key=lambda x: -sum(r["cost"] for r in x[1])):
        print(f"  {role[:20]:<20} {len(m):3d} sessions  US$ {sum(r['cost'] for r in m):7.2f}  median US$ {median(m, 'cost'):5.2f}  "
              f"calls {median(m, 'calls'):5.0f}  peak {median(m, 'ctx_peak') / 1000:4.0f}k  "
              f"lookups {median(m, 'lookups'):3.0f}  compactions {sum(r['compactions'] for r in m)}")
    every = [r for m in roles.values() for r in m]
    print(f"  total US$ {sum(r['cost'] for r in every):.2f} in {len(every)} sessions")
    print("\nper feature with more than one session")
    for name, m in sorted(features.items(), key=lambda x: -sum(r["cost"] for _, r in x[1])):
        if len(m) > 1:
            count = Counter(role for role, _ in m)
            rounds = max([*count.values(), *(int(v) for _, r in m for v in re.findall(r"\bv(\d+)$", r["title"]))])
            print(f"  {name[:40]:<40} {len(m):3d} sessions  US$ {sum(r['cost'] for _, r in m):7.2f}  rounds {rounds}  "
                  f"{', '.join(f'{role} {n}' for role, n in count.items())}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default=date.today().strftime("%Y%m%d"))
    ap.add_argument("--project", default="", help="only transcripts whose project folder contains this text")
    ap.add_argument("--json", help="saved output of `ccusage session --json`, instead of running it")
    ap.add_argument("--workers", action="store_true", help="table with calls, context and ceiling flags per session")
    ap.add_argument("--roles", action="store_true", help='medians per role and rounds per feature, from "Role · feature" titles')
    ap.add_argument("--window", nargs=2, metavar=("FROM", "TO"), default=("", "9"), help="keep sessions started between two UTC times")
    ap.add_argument("--context-files", default=CONTEXT_FILES, help="regex of the files whose reads count as lookups")
    ap.add_argument("--agy-cache", type=Path, default=Path.home() / ".t3" / "userdata" / "usage-antigravity-cache-v1.json",
                    help="T3 Code's Antigravity usage cache, read by --workers")
    ap.add_argument("--out", help="folder for sessions.json (every KPI per session)")
    args = ap.parse_args()
    try:
        if len(args.since) != 8 or not args.since.isascii() or not args.since.isdigit():
            raise ValueError
        datetime.strptime(args.since, "%Y%m%d")
    except ValueError:
        ap.error("--since must be a valid date in YYYYMMDD format")
    sys.stdout.reconfigure(encoding="utf-8")

    if args.json:
        raw = Path(args.json).read_text(encoding="utf-8")
    else:
        npx = shutil.which("npx")
        if not npx:
            sys.exit("session-cost: npx not found; install Node.js or use --json with saved ccusage output")
        result = subprocess.run([npx, "-y", CCUSAGE, "session", "--json", "--since", args.since],
                                capture_output=True, text=True, encoding="utf-8")
        if result.returncode:
            sys.exit(f"session-cost: ccusage failed: {result.stderr.strip()}")
        raw = result.stdout
    sessions = json.loads(raw)["session"]
    files = {f.stem: f for f in (Path.home() / ".claude" / "projects").glob("*/*.jsonl")}
    since, until = args.window

    def in_window(start):
        return since <= start and start[:len(until)] <= until

    rows = []
    for s in sessions:
        f = files.get(s["period"])
        if not f or args.project not in f.parent.name:
            continue
        prompt, agents, start, ctx_start, ctx_peak, rewrites, how, processed, written, calls, ctx_avg, title, shell, \
            compactions, lookups = first_prompt_and_tools(f, args.context_files)
        if not in_window(start):
            continue
        models = "+".join(m.replace("claude-", "") for m in s["modelsUsed"])
        sub = f.with_suffix("") / "subagents"
        rows.append({"start": start[:16].replace("T", " "), "prompt": prompt, "id": s["period"][:8], "cost": s["totalCost"],
                     "tokens": s["totalTokens"], "models": models,
                     "agents": agents, "subagent_files": len(list(sub.glob("*.jsonl"))) if sub.exists() else 0,
                     "ctx": f"{ctx_start // 1000}k>{ctx_peak // 1000}k", "rewrites": rewrites,
                     "mode": how, "processed": processed, "written": written, "project": f.parent.name,
                     "session": s["period"], "ctx_start": ctx_start, "ctx_peak": ctx_peak, "utc": start,
                     "input": s.get("inputTokens", 0), "output": s.get("outputTokens", 0),
                     "cache_write": s.get("cacheCreationTokens", 0), "cache_read": s.get("cacheReadTokens", 0),
                     "calls": calls, "ctx_base": ctx_start, "ctx_avg": ctx_avg, "title": title,
                     "compactions": compactions, "lookups": lookups,
                     "flags": flags(ctx_start, calls, ctx_peak, models, shell)})

    same = defaultdict(list)
    for r in rows:
        same[r["prompt"]].append(r)
    for r in rows:
        r["group"] = f"loop: {r['prompt'][:45]}" if len(same[r["prompt"]]) > 1 and r["prompt"] else "interactive"

    rows.sort(key=lambda r: r["start"])
    for r in rows:
        print(f"{r['start']} UTC  {r['id']}  {r['models']:<18} US$ {r['cost']:7.2f}  {r['tokens'] / 1e6:6.1f} M tok  "
              f"ctx {r['ctx']:<10} rewrites {r['rewrites']}  agents {r['agents']} (files {r['subagent_files']})  "
              f"{r['group'] if r['group'] != 'interactive' else 'interactive: ' + r['prompt'][:40]}")
    groups = defaultdict(lambda: [0, 0.0, 0])
    for r in rows:
        g = groups[r["group"]]
        g[0] += 1
        g[1] += r["cost"]
        g[2] += r["agents"]
    print("\nper group")
    for name, (n, cost, agents) in sorted(groups.items(), key=lambda x: -x[1][1]):
        print(f"  {name:<56} {n:3d} sessions  US$ {cost:7.2f}  avg {cost / n:5.2f}  agent calls {agents}")
    print(f"  total US$ {sum(r['cost'] for r in rows):.2f} in {len(rows)} sessions")

    modes = defaultdict(lambda: {"sessions": 0, "cost": 0.0, "processed": 0, "written": 0})
    for r in rows:
        m = modes[r["mode"]]
        m["sessions"] += 1
        m["cost"] += r["cost"]
        m["processed"] += r["processed"]
        m["written"] += r["written"]
    total = sum(r["cost"] for r in rows) or 1
    print("\nper work mode (processed/output = tokens read and written per token the model wrote)")
    for name, m in sorted(modes.items(), key=lambda x: -x[1]["cost"]):
        ratio = m["processed"] / m["written"] if m["written"] else 0
        print(f"  {name:<26} {m['sessions']:4d} sessions  US$ {m['cost']:8.2f}  {m['cost'] / total:4.0%}  processed/output {ratio:6.0f}")
    steer = modes["steering a loop"]["cost"] if "steering a loop" in modes else 0
    print(f"  steering share of the spend: {steer / total:.0%}")

    agy = [r for r in antigravity(args.agy_cache, args.since) if in_window(r["utc"])] if args.workers else []
    if args.workers:
        print("\nper worker (UTC, calls, context: startup / average / peak)")
        for r in rows:
            print(f"  {r['start'][5:]}  {r['models']:<18} US$ {r['cost']:7.2f}  {r['tokens'] / 1e6:6.1f} M tok  "
                  f"calls {r['calls']:4d}  base {r['ctx_base'] // 1000:4d}k  avg {r['ctx_avg'] // 1000:4d}k  "
                  f"peak {r['ctx_peak'] // 1000:4d}k  compact {r['compactions']}  "
                  f"lookups {r['lookups']:2d}  {r['flags']:<18} {r['title'][:40]}")
    if agy:
        print("\nper Antigravity session (UTC, all projects, no cost)")
        for r in agy:
            print(f"  {r['utc'][5:16].replace('T', ' ')}  {r['models']:<18} {r['session'][:8]}  calls {r['calls']:4d}  "
                  f"base {r['ctx_base'] // 1000:4d}k  avg {r['ctx_avg'] // 1000:4d}k  peak {r['ctx_peak'] // 1000:4d}k  {r['flags']}")
    if args.roles:
        by_role(rows)

    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        data = json.dumps({"since": args.since, "project": args.project, "sessions": rows, "antigravity": agy},
                          ensure_ascii=False)
        (out / "sessions.json").write_text(data, encoding="utf-8")
        print(f"\nwrote {out / 'sessions.json'} (every KPI per session)")


if __name__ == "__main__":
    main()
