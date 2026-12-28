#!/usr/bin/env python3
"""mac/run_long_context.py PLAN.json OUT - one series of the question on a long
context (ADR 9) on the Mac.

It is mac/run_series.py, unchanged, with two of its functions replaced by the
two below; that file's own trials are keyed by its bytes, so a question of its
own is asked from here and not from there:
  - evals_run puts mac-questions/long_context_bench.py to the server, for the
    side the plan's unit names, and holds the records to scripts/long_context.py.
    The server's own log has to say, before the first question, that it gives
    the context the rule asks for;
  - trial_refused runs the trial by this runner, and keys it by the files of
    this question too.
A plan of another rule is refused: mac/run_series.py runs those.
"""
import hashlib
import importlib.util
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("mac_run_series", os.path.join(ROOT, "mac", "run_series.py"))
mac = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mac)
rs = mac.rs

RULES = ("mac-questions/long-context.json", "mac-questions/long-context-trial.json")
CHECK = ("scripts", "long_context.py")
BENCH = ("mac-questions", "long_context_bench.py")
# What a trial of this question was measured with: all that mac/run_series.py
# names, and this question's own code, rule and text.
TRIAL_CODE = mac.TRIAL_CODE + (("mac", "run_long_context.py"), CHECK, BENCH, ("mac-questions", "long-context.json"),
                               ("mac-questions", "working-text.md"))


def checked(plan, what, udir):
    """What scripts/long_context.py says of the unit: (it passes, its words)."""
    r = rs.run([sys.executable, "-I", os.path.join(ROOT, *CHECK), what, udir],
               env=dict(os.environ, BOUNDARY=plan["flagship"]["dir"], RULE=rs.rule_file(plan)))
    return r.returncode == 0, r.stdout + r.stderr


def evals_run(plan, unit, udir, base, home, m):
    """The planted instructions after the side's entries, put to the server
    that is up. As mac/run_series.py's own, but for the bench and the check."""
    ok, said = checked(plan, "context", udir)
    if not ok:
        m["failed"] = said.strip()[-300:]
        return m
    args = mac.embed_args(plan)
    embed = "http://127.0.0.1:" + plan["embed"]["port"]
    with open(os.path.join(udir, "embed.log"), "w") as log:
        proc = mac.serve(plan, args, log, home)
        try:
            if not mac.up(proc, embed, 120):
                m["failed"] = "the embedding model's server did not start"
                return m
            m["embed_args"] = args
            limit = rs.evals_deadline(unit)
            env = {"PATH": "/usr/bin:/bin", "HOME": home, "TMPDIR": home, "FLAGSHIP": plan["flagship"]["dir"],
                   "RULE": rs.rule_file(plan), "SIDE": unit["side"], "DEADLINE_S": str(limit)}
            r = rs.run([plan["client"]["python"], "-I", os.path.join(ROOT, *BENCH), "run", base, unit["model"], embed, udir],
                       env=env, cwd=home, timeout=limit + rs.GRACE_S)
        finally:
            mac.stop(proc)
    m["client_exit"] = r.returncode
    with open(os.path.join(udir, "client.log"), "w") as f:
        f.write(r.stdout + r.stderr)
    if r.returncode != 0:
        m["failed"] = "the evals did not finish: " + ((r.stdout + r.stderr).strip().splitlines() or ["no word"])[-1][-300:]
        return m
    ok, said = checked(plan, "unit", udir)
    with open(os.path.join(udir, "recompute.txt"), "w") as f:
        f.write(said)
    if not ok:
        m["failed"] = "the evals' records are not whole: " + said.strip().splitlines()[0][-300:]
    else:
        m["ended"] = rs.utc()
    return m


def trial_refused(plan, out, inv):
    """Why the series may not start, or None: as mac/run_series.py's own, by
    this runner and with this question's files in the key."""
    if not plan.get("trial"):
        return None
    path = os.path.join(ROOT, plan["trial"])
    with open(path, encoding="utf-8") as f:
        trial = json.load(f)
    used = [path, rs.rule_file(trial)] + [os.path.join(ROOT, *f) for f in TRIAL_CODE]
    key = hashlib.sha256("".join(map(rs.sha256, used)).encode()).hexdigest()[:12]
    where = os.path.join(os.path.dirname(os.path.abspath(out)), "trial-" + key)
    r = rs.run([sys.executable, "-I", os.path.abspath(__file__), path, where], timeout=3600)
    whole = r.returncode == 0 and all(os.path.isfile(os.path.join(where, "units", u["id"], "done")) for u in trial["units"])
    inv["trial"] = {"plan": plan["trial"], "plan_sha256": rs.sha256(path), "state": "whole" if whole else "not whole"}
    return None if whole else "its trial is not whole: " + ((r.stdout + r.stderr).strip().splitlines() or ["no answer"])[-1][-300:]


mac.evals_run, mac.trial_refused = evals_run, trial_refused


def main(argv):
    if len(argv) != 2:
        sys.exit(__doc__)
    with open(argv[0], encoding="utf-8") as f:
        plan = json.load(f)
    if plan.get("rule") not in RULES or not all(u.get("evals") and u.get("side") for u in plan["units"]):
        sys.exit("REFUSED  this runner measures the question on a long context, a side in each unit; mac/run_series.py runs the other plans")
    return mac.main(argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
