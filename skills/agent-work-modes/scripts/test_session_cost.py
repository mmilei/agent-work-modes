"""Offline command-boundary checks: python skills/agent-work-modes/scripts/test_session_cost.py."""
import contextlib
import io
import re
import runpy
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

SCRIPT = str(Path(__file__).with_name("session-cost.py"))


def run(arguments, *, executable="npx.cmd", returncode=0):
    output, calls = io.StringIO(), []
    output.reconfigure = lambda **kw: None

    def command(args, **kwargs):
        calls.append((args, kwargs))
        return subprocess.CompletedProcess(args, returncode, '{"session": []}', "stub failure")

    with patch.object(sys, "argv", [SCRIPT, *arguments]), patch("shutil.which", return_value=executable), \
         patch("subprocess.run", command), patch.object(Path, "read_text", return_value='{"session": []}'), \
         patch.object(Path, "glob", return_value=[]), contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
        try:
            runpy.run_path(SCRIPT, run_name="__main__")
            code = 0
        except SystemExit as exc:
            code = exc.code
    return code, calls, output.getvalue()


code, calls, output = run(["--since", "20261107"])
assert code == 0 and len(calls) == 1
args, kwargs = calls[0]
assert args == ["npx.cmd", "-y", "ccusage@20.0.37", "session", "--json", "--since", "20261107"]
assert not kwargs.get("shell"), "never build a shell command from input"
for invalid in ("20261107&echo", "20260230", "2026117", "２０２６１１０７"):
    code, calls, _ = run(["--since", invalid])
    assert code == 2 and not calls, "reject malformed dates before invoking npx.cmd"
code, calls, _ = run(["--json", "saved.json"])
assert code == 0 and not calls, "saved output must work offline without npx"
code, calls, _ = run([], executable=None)
assert code and not calls, "missing npx must give an explicit error"
code, calls, _ = run([], returncode=1)
assert code and len(calls) == 1, "do not parse failed command output as usage"


def call(mid, read, write, ts):
    usage = {"input_tokens": 5, "cache_read_input_tokens": read, "cache_creation_input_tokens": write, "output_tokens": 9}
    return {"type": "assistant", "requestId": mid, "timestamp": ts, "message": {"id": mid, "usage": usage, "content": []}}


import json
import tempfile
with tempfile.TemporaryDirectory() as home:
    folder = Path(home, ".claude", "projects", "repo")
    folder.mkdir(parents=True)
    lines = [{"type": "user", "timestamp": "2026-11-01T10:00:00Z", "message": {"content": "do it"}},
             call("a", 0, 40000, "2026-11-01T10:00:01Z"),
             call("a", 0, 40000, "2026-11-01T10:00:01Z"),   # same call logged twice: count once
             call("b", 40000, 2000, "2026-11-01T10:00:05Z"),
             call("big-tool-result", 30000, 31000, "2026-11-01T10:00:09Z"),  # no pause: not an expired cache
             {"type": "assistant", "timestamp": "2026-11-01T10:00:10Z", "message": {"usage": {}, "content": []}},
             call("c", 0, 42000, "2026-11-01T13:00:00Z")]  # cache expired: whole context written again
    Path(folder, "s1.jsonl").write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")
    saved = Path(home, "ccusage.json")
    saved.write_text(json.dumps({"session": [{"period": "s1", "totalCost": 1.0, "totalTokens": 1, "modelsUsed": ["claude-x"]}]}))
    output = io.StringIO()
    output.reconfigure = lambda **kw: None
    with patch.object(sys, "argv", [SCRIPT, "--json", str(saved)]), patch.object(Path, "home", return_value=Path(home)), \
         contextlib.redirect_stdout(output):
        runpy.run_path(SCRIPT, run_name="__main__")
    assert "ctx 40k>61k" in output.getvalue(), "startup and peak context per session, empty entries skipped"
    assert "rewrites 1" in output.getvalue(), "count a full cache rewrite after a pause, not the first write"
# --workers: calls, base/avg/peak, title and the ceiling flags, from a synthetic worker that only runs git
def bash(mid, read, cmd):
    e = call(mid, read, 0, "2026-11-02T10:00:00Z")
    e["message"]["content"] = [{"type": "tool_use", "name": "Bash", "id": mid, "input": {"command": cmd}}]
    return e


with tempfile.TemporaryDirectory() as home:
    folder = Path(home, ".claude", "projects", "repo")
    folder.mkdir(parents=True)
    lines = [{"type": "custom-title", "customTitle": "first"}, {"type": "custom-title", "customTitle": "Worker title"},
             bash("a", 50000, "git status"), bash("a", 50000, "git status"), bash("b", 100000, "git log"),
             bash("c", 200000, "git commit -m x")]
    Path(folder, "w1.jsonl").write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")
    lines.append(bash("d", 210000, "pytest -q"))  # one build command: the model is not only doing git
    Path(folder, "w2.jsonl").write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")
    saved = Path(home, "ccusage.json")
    saved.write_text(json.dumps({"session": [{"period": p, "totalCost": 2.0, "totalTokens": 1, "modelsUsed": ["claude-opus-5"]}
                                             for p in ("w1", "w2")]}))
    output = io.StringIO()
    output.reconfigure = lambda **kw: None
    with patch.object(sys, "argv", [SCRIPT, "--since", "20261101", "--json", str(saved), "--workers", "--out", home]), \
         patch.object(Path, "home", return_value=Path(home)), contextlib.redirect_stdout(output):
        runpy.run_path(SCRIPT, run_name="__main__")
    rows = {r["session"]: r for r in json.loads(Path(home, "sessions.json").read_text(encoding="utf-8"))["sessions"]}
    w1, w2 = rows["w1"], rows["w2"]
    assert (w1["calls"], w1["ctx_base"], w1["ctx_peak"], w1["ctx_avg"]) == (3, 50005, 200005, 116671), "dedupe by message id"
    assert w1["title"] == "Worker title" and w1["flags"] == "BASE PEAK MODEL"
    assert w2["flags"] == "BASE PEAK", "a build/test command lifts the MODEL flag"
    assert "per worker" in output.getvalue() and "Worker title" in output.getvalue()


# --roles, --window, compactions, lookups and the Antigravity cache, all from synthetic files
def worker(title, *entries, start="2026-11-02T10:00:00Z"):
    return [{"type": "custom-title", "customTitle": title},
            {"type": "user", "timestamp": start, "message": {"content": "go"}}, *entries]


def tool(mid, name, **arguments):
    e = call(mid, 1000, 0, "2026-11-02T10:00:01Z")
    e["message"]["content"] = [{"type": "tool_use", "name": name, "id": mid, "input": arguments}]
    return e


with tempfile.TemporaryDirectory() as home:
    folder = Path(home, ".claude", "projects", "repo")
    folder.mkdir(parents=True)
    sessions = {
        "fix1": worker("Fix · long header: double sound", tool("a", "ToolSearch", query="x"), tool("a", "ToolSearch", query="x"),
                       tool("b", "Read", file_path="C:/r/AGENTS.md"), tool("c", "Bash", command="cat docs/RULES.md"),
                       tool("d", "Read", file_path="C:/r/main.py"), {"type": "system", "subtype": "compact_boundary"},
                       {"type": "user", "isCompactSummary": True, "message": {"content": "summary"}}),
        "fix2": worker("Fix · Long header · v2", tool("a", "Bash", command="ls")),
        "review": worker("Review · long header online (re-check)", tool("a", "Bash", command="ls")),
        "other": worker("Fix · menu v3", tool("a", "Bash", command="ls")),
        "menu": worker("Review · menu", tool("a", "Bash", command="ls")),
        "captain": worker("no role here", tool("a", "Bash", command="ls")),
        "late": worker("Fix · long header v4", tool("a", "Bash", command="ls"), start="2026-11-02T12:00:00Z")}
    for name, lines in sessions.items():
        Path(folder, f"{name}.jsonl").write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")
    saved, agy = Path(home, "ccusage.json"), Path(home, "agy.json")
    saved.write_text(json.dumps({"session": [{"period": p, "totalCost": c, "totalTokens": 1, "modelsUsed": ["claude-x"]}
                                             for p, c in zip(sessions, (1.0, 3.0, 5.0, 1.0, 1.0, 100.0, 50.0))]}))
    ms = 1793613600000  # 2026-11-02T10:00:00Z
    one, two = [ms, 0, 1, 25000, 0, 0, 9, 0, "k1", 1, 4, 2, []], [ms + 9000, 2, 1, 1000, 160000, 500, 9, 0, "k2", 1, 4, 2, []]
    cache = {"version": 1, "strings": ["gemini-x", "s", ""], "databases": {
        "C:\\agy\\conv-1.db": {"f": "", "c": [one, two, [ms - 5000, *one[1:]], one, two, two]},  # repeats of two calls
        "/agy/old.db": {"f": "", "c": [[ms - 10 * 86400000, *one[1:]]]}, "/agy/broken.db": {"f": "", "n": True}}}

    def report(*extra):
        output, errors = io.StringIO(), io.StringIO()
        output.reconfigure = lambda **kw: None
        with patch.object(sys, "argv", [SCRIPT, "--since", "20261101", "--json", str(saved), "--workers", "--roles", "--out", home,
                                        "--window", "2026-11-02T10:00", "2026-11-02T10:00", "--agy-cache", str(agy), *extra]), \
             patch.object(Path, "home", return_value=Path(home)), contextlib.redirect_stdout(output), \
             contextlib.redirect_stderr(errors):
            runpy.run_path(SCRIPT, run_name="__main__")
        return output.getvalue(), errors.getvalue(), json.loads(Path(home, "sessions.json").read_text(encoding="utf-8"))

    text, errors, data = report()
    assert not errors and data["antigravity"] == [], "a missing Antigravity cache is not an error"
    rows = {r["session"]: r for r in data["sessions"]}
    assert "late" not in rows and len(rows) == 6, "--window includes its last minute and drops later sessions"
    assert (rows["fix1"]["compactions"], rows["fix1"]["lookups"]) == (1, 2), "one compaction; a repeated block counts once"
    assert (rows["fix2"]["compactions"], rows["fix2"]["lookups"]) == (0, 0)
    roles = text.split("per role (medians)")[1]
    assert re.search(r"Fix +3 sessions +US\$ +5\.00 +median US\$ +1\.00", roles)
    assert "total US$ 11.00 in 5 sessions" in roles, "sessions without a role stay out"
    assert re.search(r"long header +3 sessions +US\$ +9\.00 +rounds 2 +Fix 2, Review 1", roles), "chain grouped by feature"
    assert re.search(r"menu +2 sessions +US\$ +2\.00 +rounds 3 ", roles), "the version suffix sets the rounds"
    agy.write_text(json.dumps(cache), encoding="utf-8")
    text, errors, data = report("--context-files", r"RULES\.md")
    assert {r["session"]: r["lookups"] for r in data["sessions"]}["fix1"] == 2, "ToolSearch plus the custom file"
    (row,) = data["antigravity"]
    assert (row["session"], row["calls"], row["ctx_base"], row["ctx_peak"]) == ("conv-1", 2, 25000, 161500), "dedupe by key"
    assert row["models"] == "gemini-x" and row["flags"] == "PEAK" and row["utc"] == "2026-11-02T10:00:00Z" and "per Antigravity session" in text
    for broken in ('{"version": 2}', '{"version": 1, "databases": {"a": {"c": [[1]]}}}', "[]", "{"):
        agy.write_text(broken, encoding="utf-8")
        _, errors, data = report()
        assert "Antigravity cache skipped" in errors and data["antigravity"] == [], "an unknown format never stops the report"
print("ok")
