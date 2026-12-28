#!/usr/bin/env python3
"""series_stop.py - the workstation's runner stopped, and made to wait for what
does not come, in seconds and with no Docker: a stand-in keeps a file for each
container that is up, and its client hangs.

  - SIGTERM while a unit measures, twice: every container is gone, the unit is
    left half done, the series says so, and the exit code is 143. The same when
    it comes while a unit that ended is being cleared away;
  - containers a killed invocation left are removed before the first of the
    next one starts, whatever that one measures;
  - a load, a run of evals and a docker that hang fail their unit at their
    limit, and leave nothing up;
  - a power limit no unit is for stops the series: it would end well with
    nothing measured;
  - a unit of evals is measured by the rule its plan names, and told its limit;
  - the Mac's series does not start until the trial its plan names is whole,
    and the trial's records are beside the series and not in it.

BOUNDARY names the unpacked release, flagship v1.10.0. The runners themselves
are tested whole by tests/series.sh, tests/mac_series.sh and
tests/metal_cuda_bench.sh. tests/series-stop-plants.tsv breaks each in turn.
"""
import contextlib
import importlib.util
import io
import json
import os
import re
import signal
import subprocess
import sys
import tarfile
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RELEASE = os.environ["BOUNDARY"]
RUNNER = os.path.join(ROOT, "workstation", "run_series.py")
failed = 0
FAKE = r"""#!/bin/sh
printf '%s\n' "$*" >>"$FAKE/calls"
name="" prev=""
for a in "$@"; do [ "$prev" = --name ] && name="$a"; prev="$a"; done
case "$1" in
  run)
    [ -e "$FAKE/dead" ] && exec sleep 20
    : >"$FAKE/up/$name"
    case "$name" in
      series-probe) rm "$FAKE/up/$name"; echo ready ;;
      series-client) [ -e "$FAKE/refuses" ] && { rm "$FAKE/up/$name"; exit 1; }; exec sleep 20 ;;
    esac ;;
  rm) shift; for n in "$@"; do rm -f "$FAKE/up/$n"; done ;;
  logs) : >"$FAKE/logs"; [ -e "$FAKE/slow" ] && sleep 1; cat "$FAKE/talk" ;;
esac
exit 0
"""
TALK = """print_info: file type   = Q4_K - Medium
load_tensors: offloaded 41/41 layers to GPU
llama_context: n_ctx         = 8192
llama_context: n_batch       = 2048
llama_context: n_ubatch      = 512
llama_context: Flash Attention enabled
llama_kv_cache: size = 10.00 MiB, K (f16): 5.00 MiB, V (f16): 5.00 MiB
"""


def check(what, ok, why=""):
    global failed
    print("%s  %s" % ("PASS" if ok else "FAIL", what if ok or not why else "%s: %s" % (what, why)), flush=True)
    failed = failed or (0 if ok else 1)


def module(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def until(what, seconds=15):
    t0 = time.time()
    while time.time() - t0 < seconds:
        if what():
            return True
        time.sleep(0.02)
    return False


class Case:
    """A directory with the stand-in, a small release, a model and a plan."""

    def __init__(self, top, name, *flags):
        self.dir = os.path.join(top, name)
        self.fake = os.path.join(self.dir, "fake")
        self.out = os.path.join(self.dir, "out")
        os.makedirs(os.path.join(self.fake, "up"))
        os.makedirs(os.path.join(self.dir, "bin"))
        for path, text in ((os.path.join(self.dir, "bin", "docker"), FAKE), (os.path.join(self.fake, "talk"), TALK),
                           (os.path.join(self.dir, "m.gguf"), "weights")) + tuple((os.path.join(self.fake, f), "") for f in flags):
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        os.chmod(os.path.join(self.dir, "bin", "docker"), 0o700)
        archive = os.path.join(self.dir, "release.tar.gz")
        with tarfile.open(archive, "w:gz") as t:
            m = tarfile.TarInfo("release-1/a.txt")
            m.size = 3
            t.addfile(m, io.BytesIO(b"one"))
        with open(os.path.join(self.dir, "models.lock"), "w", encoding="utf-8") as f:
            f.write("m https://example.test/m.gguf %s Apache-2.0 unpinned\n" % rs.sha256(os.path.join(self.dir, "m.gguf")))
        self.env = {"PATH": os.path.join(self.dir, "bin") + ":/usr/bin:/bin", "FAKE": self.fake, "PYTHONDONTWRITEBYTECODE": "1",
                    "SERIES_SKIP_ISOLATION_CHECK": "a test", "MODELS_LOCK": os.path.join(self.dir, "models.lock")}
        self.plan = {"series": "test", "accelerator": "none", "models_dir": self.dir, "images": {"server": "s", "client": "c"},
                     "flagship": {"tag": "t", "sha256": rs.sha256(archive), "archive": archive, "dir": os.path.join(self.dir, "release"),
                                  "unpack": True},
                     "embed": {"model": "e", "file": "/none", "args": []}, "server": {"args": [], "gpu_flags": []},
                     "units": [{"id": "u", "model": "m", "levels": [1], "min_seconds": 0}]}

    def write(self):
        path = os.path.join(self.dir, "plan.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.plan, f)
        return path

    def calls(self):
        try:
            return open(os.path.join(self.fake, "calls"), encoding="utf-8").read()
        except OSError:
            return ""

    def up(self):
        return sorted(os.listdir(os.path.join(self.fake, "up")))

    def said(self):
        return json.load(open(os.path.join(self.out, "series.json"), encoding="utf-8"))["invocations"][-1]

    def here(self, *more):
        """The runner in this process, its preflight taken as passed, so that
        its limits can be made short."""
        keep, real = dict(os.environ), rs.preflight
        os.environ.update(self.env)
        rs.preflight = lambda *_: ({"at": rs.utc(), "conditions": {}}, None)
        t0 = time.time()
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                return rs.main([self.write(), self.out] + list(more)), time.time() - t0
        finally:
            rs.preflight = real
            os.environ.clear()
            os.environ.update(keep)


def stopped(case, when, what):
    p = subprocess.Popen([sys.executable, "-I", RUNNER, case.write(), case.out], env=case.env,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    came = until(when)
    p.send_signal(signal.SIGTERM)
    time.sleep(0.1)
    p.send_signal(signal.SIGTERM)
    try:
        text = p.communicate(timeout=15)[0]
    except subprocess.TimeoutExpired:
        p.kill()
        text = "it did not end; " + p.communicate()[0]
    said = case.said()
    ok = (came and p.returncode == 143 and not case.up() and said["units"] == {"u": "stopped by SIGTERM"} and "stopped" in said
          and os.path.isfile(os.path.join(case.out, "units", "u.partial", "server.log")))
    check(what, ok, "exit %s, still up: %s, %s, %s" % (p.returncode, case.up(), said["units"], text.strip()[-200:]))


def runner(top):
    case = Case(top, "stop")
    for left in ("series-embed", "series-client"):
        open(os.path.join(case.fake, "up", left), "w").close()
    stopped(case, lambda: "--name series-client" in case.calls(),
            "SIGTERM while a unit measures, twice: no container is left, the unit is half done, the exit code is 143")
    first = case.calls().split("run -d")[0]
    check("what a killed invocation left is removed before the first container starts",
          "rm -f " in first and all(n in first for n in ("series-server", "series-embed", "series-client", "series-probe")), first)
    case = Case(top, "ended", "refuses", "slow")
    stopped(case, lambda: os.path.exists(os.path.join(case.fake, "logs")),
            "SIGTERM while a unit that ended is cleared away: the same")

    t0 = time.time()
    r = rs.run(["sh", "-c", "echo said; exec sleep 5"], timeout=0.5)
    check("a command that outlives its limit is ended, with the code 124 and what it had said",
          (r.returncode, r.stdout) == (124, "said\n") and time.time() - t0 < 3, (r.returncode, r.stdout))
    grace, level, wait = rs.GRACE_S, rs.LEVEL_S, rs.WAIT_S
    case = Case(top, "load")
    rs.LEVEL_S = 1
    code, took = case.here()
    rs.LEVEL_S = level
    check("a load that hangs fails its unit at its limit, and leaves nothing up",
          code == 1 and took < 12 and case.said()["units"]["u"] == "failed: the load generator did not finish" and not case.up(),
          "%s after %.0f s, up: %s" % (case.said()["units"], took, case.up()))
    case = Case(top, "evals")
    case.plan["flagship"]["dir"], case.plan["rule"] = RELEASE, "metal-cuda/trial.json"
    case.plan["units"] = [{"id": "u", "model": "m", "evals": True, "deadline_s": 1}]
    rs.GRACE_S = 1
    code, took = case.here()
    rs.GRACE_S = grace
    check("evals that hang fail their unit at its limit, and leave nothing up",
          code == 1 and took < 15 and case.said()["units"]["u"] == "failed: the evals did not finish" and not case.up(),
          "%s after %.0f s, up: %s" % (case.said()["units"], took, case.up()))
    check("a unit of evals is measured by the rule its plan names, and is told its limit",
          "/metal-cuda/trial.json:/work/rule.json:ro" in case.calls() and "DEADLINE_S=1 " in case.calls())
    case = Case(top, "dead", "dead")
    rs.WAIT_S = 1
    code, took = case.here()
    rs.WAIT_S = wait
    check("a docker that does not answer fails the unit",
          code == 1 and took < 12 and "it did not end in 1 s" in case.said()["units"]["u"], "%s after %.0f s" % (case.said()["units"], took))
    case = Case(top, "watts")
    code, _ = case.here("--power-limit-w", "450")
    check("a power limit no unit is for stops the series", code == 1 and "no unit of the plan is for 450 W" in case.said().get("refused", ""),
          "exit %s, %s" % (code, case.said()))


def trial(top):
    mac = module("mac_run_series", "mac", "run_series.py")
    out = os.path.join(top, "mac", "m4pro-35")
    os.makedirs(out)
    plan = {"trial": "mac/trials/metal-cuda.json"}
    asked, real = [], mac.rs.run

    def ran(code, whole):
        def run(cmd, **_):
            asked.append(cmd)
            if whole:
                os.makedirs(os.path.join(cmd[-1], "units", "qwen3-0.6b-q8"), exist_ok=True)
                open(os.path.join(cmd[-1], "units", "qwen3-0.6b-q8", "done"), "w").close()
            return subprocess.CompletedProcess(cmd, code, "FAIL  the evals did not finish\n", "")
        return run
    try:
        inv = {}
        mac.rs.run = ran(1, False)
        why = mac.trial_refused(plan, out, inv)
        check("the Mac's series does not start after a trial that failed", bool(why) and "the evals did not finish" in why
              and inv["trial"]["state"] == "not whole", why)
        mac.rs.run = ran(0, False)
        check("nor after one that measured nothing and ended well", bool(mac.trial_refused(plan, out, {})))
        mac.rs.run = ran(0, True)
        inv = {}
        check("it starts after one that is whole, and says so", mac.trial_refused(plan, out, inv) is None and inv["trial"]["state"] == "whole")
        where = asked[-1][-1]
        check("the trial's records are beside the series and not in it",
              os.path.dirname(where) == os.path.dirname(out) and not os.listdir(out), where)
        check("a plan that names no trial runs none", mac.trial_refused({}, out, {}) is None and len(asked) == 3)
        sha = mac.rs.sha256
        mac.rs.sha256 = lambda p: "0" * 64 if p.endswith("bench.py") else sha(p)
        mac.trial_refused(plan, out, {})
        mac.rs.sha256 = sha
        check("a bench that changed asks for another trial", asked[-1][-1] != where)
        src = open(os.path.join(ROOT, "mac", "run_series.py"), encoding="utf-8").read()
        named = sorted(set(re.findall(r'os\.path\.join\(ROOT, "([^"]+)", "([^"]+\.py)"\)', src)))
        for d, f in named:
            mac.rs.sha256 = lambda p, f=f: "0" * 64 if p.endswith(os.sep + f) else sha(p)
            mac.trial_refused(plan, out, {})
            mac.rs.sha256 = sha
            check("a change to %s/%s, which the runner runs, asks for another trial" % (d, f), asked[-1][-1] != where)
        check("the runner names the files it runs", len(named) >= 4, named)
    finally:
        mac.rs.run = real


sys.dont_write_bytecode = True
rs = module("run_series", "workstation", "run_series.py")
with tempfile.TemporaryDirectory(prefix="series-stop-") as work:
    runner(work)
    trial(work)
sys.exit(failed)
