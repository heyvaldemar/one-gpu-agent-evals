#!/usr/bin/env python3
"""mac/run_series.py PLAN.json OUT - one series of line 1 on a Mac with Apple
silicon (ADR 5), unit by unit, resumable, with the station's rules wherever a
Mac can keep them.

The same as workstation/run_series.py: the flagship's release archive by its
sha256 and unpacked file for file, the models by the sha256 models.lock pins,
the release's server arguments, the flagship's capacity.py through
loadgen/calls.py, the recomputation of every level from its call records, a
unit either done whole (its SHA256SUMS and a `done` marker) or measured again
whole, a unit cut short or no longer what it was set aside under a name of its
own and redone, nothing deleted, and a series that does not go on once the
conditions it began under have changed.

What differs, and why (ADR 5):
  - The server is llama.cpp's own macOS arm64 release of the tag the
    flagship's CUDA image was built from (llama-server and the libraries it
    loads, Metal among them), its archive pinned by sha256 and its unpacked
    directory held to that archive file for file, link for link; the
    server's own --version goes into the series. There is no Metal image,
    and a container on macOS cannot reach the GPU.
  - It listens on 127.0.0.1, not on the release's 0.0.0.0: a Mac on a home
    network is not a closed environment, so the server is not offered to it.
    That one value is replaced, and the manifest says so; every other argument
    is the release's.
  - The client is the plan's Python, natively, with an environment of its
    own: the flagship's capacity.py, unchanged, as on the station.
  - No isolation check: the Mac is not the closed environment of ADR 3, and
    the manifest says that instead.
  - The power is read without root from ioreg every 500 ms: the system's
    input at the adapter (AppleSmartBattery's PowerTelemetryData SystemPowerIn,
    in mW), the GPU's utilization and its memory in use (AGXAccelerator's
    PerformanceStatistics), and the server's resident memory. The system's
    input is the whole machine's draw, not the GPU's: it is never set beside a
    card's board power as the same thing. A reading the Mac does not give is
    left empty, and the manifest says which it gave.
  - The battery is read with the input: its charge, its current and its
    power. An adapter too small for the load holds the input at its own
    limit and the battery gives the rest (a 65 W adapter held m4pro-2 at
    63 W), and a battery that charges takes some of the input. The manifest
    says whether the battery gave or took power during a unit; such a unit's
    input is not the machine's draw, and never a cost per token.
  - A unit runs on mains power only, with Low Power Mode off and the machine
    quiet: its one-minute load at or below the plan's max_load_1m, its GPU at
    or below max_gpu_idle_pct with no server running, and no virtual machine
    beside it. The busiest processes, by name only, go into the manifest. A
    series is not measured on a battery, at a throttled clock or beside other
    work.

A unit with "evals" is measured by metal-cuda/bench.py (ADR 7), as on the
station: the same server first started once with a talkative log, for what it
says of itself, then the release's planted instructions put to it, with the
release's embedding model on the processor in a second server on 127.0.0.1.
A plan by a rule of mac-questions/ (ADR 8) is about thinking, so its talkative
server is also asked one plain question, and the unit is not measured unless
the model thought, or did not, as the plan says.
A plan may name a "trial": a plan of its own with a small model, run whole
before the series starts (ADR 7), its records kept beside OUT and never in it.

MAC_SERIES_TEST names why the Mac's own checks (the platform, the power
source, Low Power Mode, the load) are skipped, for tests/mac_series.sh on a
Linux runner; the manifest records it, and such a series is never published.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Asked before a unit of the question on thinking, and no part of its records'
# count: it is not the release's, and the server that answers it is stopped.
PLAIN = {"messages": [{"role": "user", "content": "What is 2 + 3?"}], "seed": 1000, "temperature": 0.6}
PLAIN_S = 300
sys.path.insert(0, os.path.join(ROOT, "workstation"))
import run_series as rs  # noqa: E402  the station's helpers, one copy of each

SAMPLE_HEADER = ("t,system_power_in_mw,gpu_utilization_pct,gpu_memory_in_use_bytes,server_rss_kib,load_1m,"
                 "battery_pct,battery_instant_ma,battery_power_mw\n")
BATTERY = ["ioreg", "-r", "-w", "0", "-c", "AppleSmartBattery"]
READINGS = {
    "system_power_in_mw": (BATTERY, r'"SystemPowerIn"=([0-9]+)'),
    "gpu_utilization_pct": (["ioreg", "-r", "-d", "1", "-w", "0", "-c", "AGXAccelerator"], r'"Device Utilization %"=([0-9]+)'),
    "gpu_memory_in_use_bytes": (["ioreg", "-r", "-d", "1", "-w", "0", "-c", "AGXAccelerator"], r'"In use system memory"=([0-9]+)'),
    # The battery, from the same read as the input: its charge in percent, the
    # current through it (below zero while it gives power) and its power. Only
    # these keys are taken from the output, never its serial numbers.
    "battery_pct": (BATTERY, r'"CurrentCapacity" = ([0-9]+)'),
    "battery_instant_ma": (BATTERY, r'"InstantAmperage" = ([0-9]+)'),
    "battery_power_mw": (BATTERY, r'"BatteryPower"=([0-9]+)'),
}
# The registers that can go below zero. Every other reading is taken as it is
# printed, so a GPU's utilization can never wrap round into an idle one.
SIGNED = {"battery_instant_ma", "battery_power_mw"}


def signed(v):
    """ioreg prints a register below zero as its unsigned 64-bit value."""
    return v - (1 << 64) if v >= (1 << 63) else v


def battery_summary(rows):
    """A unit's battery, from its samples' (charge in percent, current in mA):
    the charge at its first and last sample, the lowest and highest current,
    whether the battery gave power (a current below zero, or a charge that
    fell) and whether it took some (a current above zero, or a charge that
    rose). Either way the input at the adapter is not the machine's draw:
    input_is_machine_draw is then false, and such a unit is never taken for a
    cost per token. It is true only when the current was read and neither
    happened; with no current read it is None, unknown, which is not true
    either. The unit itself is still measured: its calls do not depend on
    where its power came from."""
    pcts = [p for p, _ in rows if p is not None]
    amps = [a for _, a in rows if a is not None]
    if not pcts and not amps:
        return {"input_is_machine_draw": None, "why": "the Mac gave no battery reading"}
    steps = [b - a for a, b in zip(pcts, pcts[1:])]
    gave = bool(amps and min(amps) < 0) or any(d < 0 for d in steps)
    took = bool(amps and max(amps) > 0) or any(d > 0 for d in steps)
    return {"pct_start": pcts[0] if pcts else None, "pct_end": pcts[-1] if pcts else None,
            "min_instant_ma": min(amps) if amps else None, "max_instant_ma": max(amps) if amps else None,
            "battery_gave": gave, "battery_took": took,
            "input_is_machine_draw": False if gave or took else True if amps else None}


def out_of(cmd):
    if not shutil.which(cmd[0]):
        return ""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def readings(read=None):
    """One sample of every reading, None where the Mac does not give it; each
    command is run once per sample."""
    read = read or out_of
    cache, got = {}, {}
    for name, (cmd, pattern) in READINGS.items():
        key = tuple(cmd)
        if key not in cache:
            cache[key] = read(cmd)
        m = re.search(pattern, cache[key])
        v = int(m.group(1)) if m else None
        got[name] = signed(v) if v is not None and name in SIGNED else v
    return got


def load_1m():
    try:
        return round(os.getloadavg()[0], 2)
    except OSError:
        return None


def sysctl(name):
    return out_of(["sysctl", "-n", name]).strip() or None


class Sampler(threading.Thread):
    """The readings every 500 ms into gpu-samples.csv, from before the server
    starts to after it is gone."""

    def __init__(self, path):
        super().__init__(daemon=True)
        self.path, self.pid, self.stop, self.seen = path, None, threading.Event(), set()
        self.battery = []

    def run(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(SAMPLE_HEADER)
            while not self.stop.is_set():
                t0 = time.time()
                r = readings()
                self.seen.update(k for k, v in r.items() if v is not None)
                rss = None
                if self.pid:
                    v = out_of(["ps", "-o", "rss=", "-p", str(self.pid)]).strip()
                    rss = int(v) if v.isdigit() else None
                    if rss is not None:
                        self.seen.add("server_rss_kib")
                self.battery.append((r["battery_pct"], r["battery_instant_ma"]))
                row = [rs.utc(), r["system_power_in_mw"], r["gpu_utilization_pct"], r["gpu_memory_in_use_bytes"],
                       rss, load_1m(), r["battery_pct"], r["battery_instant_ma"], r["battery_power_mw"]]
                f.write(",".join("" if v is None else str(v) for v in row) + "\n")
                f.flush()
                self.stop.wait(max(0.0, 0.5 - (time.time() - t0)))


def python_version(python):
    return out_of([python, "-I", "-c", "import sys; print('%d.%d.%d' % sys.version_info[:3])"]).strip() or None


# Processes whose presence means a virtual machine is running beside the
# series (colima, lima, Docker Desktop, UTM, Parallels): each holds memory and
# cores the series would otherwise have.
VM_PROCESSES = ("com.apple.Virtualization.VirtualMachine", "limactl", "colima", "qemu-system-aarch64",
                "prl_vm_app", "UTM")


def processes():
    """Every process's name (basename only, never its arguments) with its CPU share."""
    out = []
    for line in out_of(["ps", "-axo", "pcpu=,comm="]).splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) == 2:
            try:
                out.append((float(parts[0]), os.path.basename(parts[1].strip())))
            except ValueError:
                pass
    return out


# The only process names a manifest may carry: the system's, the common
# browsers, and the virtual machines above. Any other name is "other", since
# a process's name can say what its owner runs.
NAMED_PROCESSES = set(VM_PROCESSES) | {
    "kernel_task", "WindowServer", "launchd", "mds", "mds_stores", "mdworker_shared", "softwareupdated",
    "backupd", "photoanalysisd", "Spotlight", "Finder", "Dock", "coreaudiod", "bluetoothd", "airportd",
    "Google Chrome", "Google Chrome Helper", "Google Chrome Helper (GPU)", "Google Chrome Helper (Renderer)",
    "Safari", "com.apple.WebKit.WebContent", "com.apple.WebKit.GPU", "firefox", "plugin-container",
    "llama-server", "python3", "python3.13"}


def busiest(procs, n=5):
    """The n busiest processes as "name share%", a name outside NAMED_PROCESSES
    written as "other"."""
    return ["%s %.0f%%" % (name if name in NAMED_PROCESSES else "other", c)
            for c, name in sorted(procs, reverse=True)[:n]]


def quiet_refusal(plan, load, gpu_idle, procs):
    """Why the Mac is not quiet enough to measure on, or None. load is the
    one-minute load, gpu_idle the GPU's utilization with no server running
    (an open page that animates, a game, a video, another model all show
    there), procs the (cpu share, name) of every process."""
    quiet = plan.get("quiet", {})
    limit = float(quiet.get("max_load_1m", 3))
    if load is None or load > limit:
        return "the Mac is not quiet: its one-minute load is %s, the plan allows %s" % (load, limit)
    gpu_limit = float(quiet.get("max_gpu_idle_pct", 10))
    if gpu_idle is None or gpu_idle > gpu_limit:
        return ("the GPU is busy with no server running: %s%% in use, the plan allows %s%%; close what draws on it "
                "(a browser page that animates, a video, another model)" % (gpu_idle, gpu_limit))
    vms = sorted({name for _, name in procs if name in VM_PROCESSES})
    if vms:
        return "a virtual machine is running beside the series (%s): stop it first" % ", ".join(vms)
    return None


def wait_quiet(check, max_wait, step, sleep):
    """check() until it says the Mac is quiet, or max_wait seconds have gone:
    a refusal for load or a busy GPU may pass as the Mac settles, any other
    (power, Low Power Mode, a virtual machine) is returned at once. Returns
    (check's last answer, seconds waited)."""
    waited = 0
    answer = check()
    while answer[1] and ("not quiet" in answer[1] or "GPU is busy" in answer[1]) and waited < max_wait:
        sleep(step)
        waited += step
        answer = check()
    return answer, waited


def max_wait(plan, test):
    """How long a Mac that is only not quiet yet is waited for: the plan's
    max_wait_s, and no wait in a test, whose checks are skipped."""
    return 0 if test else float(plan.get("quiet", {}).get("max_wait_s", 600))


def mac_state(plan, test):
    """The Mac's own checks: what it is, its power source, Low Power Mode, and
    whether it is quiet (quiet_refusal). Returns (record, why it may not run,
    or None)."""
    st = {"platform": sys.platform, "machine": os.uname().machine}
    if test:
        st["checked"] = "not checked: " + test
        return st, None
    if sys.platform != "darwin" or os.uname().machine != "arm64":
        return st, "this runner measures a Mac with Apple silicon; this is %s on %s" % (sys.platform, os.uname().machine)
    batt = out_of(["pmset", "-g", "batt"])
    st["power_source"] = "AC" if "AC Power" in batt else "battery" if "Battery Power" in batt else "unknown"
    if st["power_source"] != "AC":
        return st, "the Mac is not on mains power (%s): a series is not measured on a battery" % st["power_source"]
    lpm = re.search(r"lowpowermode\s+([01])", out_of(["pmset", "-g"]))
    st["low_power_mode"] = lpm.group(1) if lpm else "unknown"
    if st["low_power_mode"] == "1":
        return st, "Low Power Mode is on: the clocks a series would measure are not the Mac's"
    st["load_1m"] = load_1m()
    # The GPU read three times over a second and a half, the highest kept.
    idle = []
    for _ in range(3):
        idle.append(readings()["gpu_utilization_pct"])
        time.sleep(0.5)
    st["gpu_idle_pct"] = None if None in idle else max(idle)
    procs = processes()
    st["busiest"] = busiest(procs)
    return st, quiet_refusal(plan, st["load_1m"], st["gpu_idle_pct"], procs)


def release_differs(archive, root):
    """What in root is not the release archive unpacked with its top directory
    stripped: files missing, files whose bytes differ, links whose target
    differs or that are files now, and anything the archive does not hold.
    The server loads its libraries from beside it, so every one of them is
    the release's or the series does not start."""
    want = {}
    with tarfile.open(archive) as t:
        for m in t:
            if "/" not in m.name or m.isdir():
                continue
            rel = m.name.split("/", 1)[1]
            if m.issym():
                want[rel] = ("link", m.linkname)
            elif m.isfile():
                h, f = hashlib.sha256(), t.extractfile(m)
                for block in iter(lambda: f.read(1 << 20), b""):
                    h.update(block)
                want[rel] = ("file", h.hexdigest())
            else:
                want[rel] = ("other", None)
    have = {}
    for top, dirs, files in os.walk(root):
        for n in files + [d for d in dirs if os.path.islink(os.path.join(top, d))]:
            full = os.path.join(top, n)
            have[os.path.relpath(full, root)] = full
    missing, changed = [], []
    for rel, (kind, value) in want.items():
        path = have.get(rel)
        if path is None:
            missing.append(rel)
        elif not ((kind == "link" and os.path.islink(path) and os.readlink(path) == value)
                  or (kind == "file" and not os.path.islink(path) and rs.sha256(path) == value)):
            changed.append(rel)
    extra = [n for n in have if n not in want]
    return len(want), sorted(missing), sorted(changed), sorted(extra)


def preflight(plan, test):
    pre = {"at": rs.utc(), "isolation": {"state": "not a closed environment",
                                         "why": "a Mac on a home network (ADR 5); the server listens on 127.0.0.1 only"}}
    # Waited for like a unit: a Mac whose GPU is still drawing a page it just
    # closed is given time to settle, not refused (3 December).
    (st, why), waited = wait_quiet(lambda: mac_state(plan, test), max_wait(plan, test), 15, time.sleep)
    st["waited_s"] = waited
    pre["mac"] = st
    if why:
        return pre, why
    server = plan["server"]
    binary = server["binary"]
    got = rs.sha256(server["archive"]) if os.path.isfile(server["archive"]) else None
    pre["server"] = {"archive_sha256": got, "build": server.get("build")}
    if got != server["archive_sha256"]:
        return pre, "the server's release archive is %s, the plan pins %s" % (got, server["archive_sha256"])
    count, missing, changed, extra = release_differs(server["archive"], server["dir"])
    pre["server"]["unpacked"] = {"files": count, "missing": len(missing), "changed": len(changed), "extra": len(extra)}
    if missing or changed or extra or not os.path.realpath(binary).startswith(os.path.realpath(server["dir"]) + os.sep):
        return pre, ("the server's directory %s is not its release archive unpacked: %d missing, %d changed, %d not in it "
                     "(first: %s)" % (server["dir"], len(missing), len(changed), len(extra),
                                      ", ".join((missing + changed + extra)[:3]) or "the binary is outside it"))
    # Its own word on what it is, asked only once its bytes are the pinned ones.
    version = rs.run([binary, "--version"], timeout=30)
    pre["server"]["version"] = (version.stdout + version.stderr).strip()[-400:]
    py = plan["client"]["python"]
    pre["client"] = {"python": python_version(py)}
    if not (pre["client"]["python"] or "").startswith(plan["client"]["python_version"] + "."):
        return pre, "the client's Python is %s, the plan wants %s" % (pre["client"]["python"], plan["client"]["python_version"])
    archive = plan["flagship"]["archive"]
    got = rs.sha256(archive) if os.path.isfile(archive) else None
    pre["flagship"] = {"tag": plan["flagship"]["tag"], "archive_sha256": got}
    if got != plan["flagship"]["sha256"]:
        return pre, "the flagship's archive is %s, the plan pins %s" % (got, plan["flagship"]["sha256"])
    count, missing, changed, extra = rs.not_unpacked(archive, plan["flagship"]["dir"])
    pre["flagship"]["unpacked"] = {"files": count, "missing": len(missing), "changed": len(changed), "extra": len(extra)}
    if missing or changed or extra:
        return pre, ("the flagship's release at %s is not its archive unpacked: %d missing, %d changed, %d not in it"
                     % (plan["flagship"]["dir"], len(missing), len(changed), len(extra)))
    lock, seen = rs.models_lock(), {}
    for unit in plan["units"]:
        name = unit["model"]
        if name in seen:
            continue
        if name not in lock:
            return pre, "models.lock has no line for %s" % name
        path = os.path.join(plan["models_dir"], name + ".gguf")
        got = rs.sha256(path) if os.path.isfile(path) else None
        seen[name] = {"sha256": got, "pinned": lock[name]["sha256"], "license": lock[name]["license"]}
        if got != lock[name]["sha256"]:
            pre["models"] = seen
            return pre, "%s is %s, models.lock pins %s" % (name, got, lock[name]["sha256"])
    pre["models"] = seen
    embed, why = rs.embed_refused(plan)
    if embed:
        pre["embed"] = embed
    if why:
        return pre, why
    product = out_of(["sw_vers", "-productVersion"]).strip()
    # What a series' numbers depend on and the Mac can see. The operating
    # system by its major and minor version only, never its build (AGENTS.md).
    pre["conditions"] = {"chip": sysctl("machdep.cpu.brand_string"), "memory_bytes": sysctl("hw.memsize"),
                         "cpus": sysctl("hw.ncpu"), "macos": ".".join(product.split(".")[:2]) or None,
                         "server_archive_sha256": server["archive_sha256"], "client_python": pre["client"]["python"]}
    return pre, None


def local_args(plan, unit):
    """The release's arguments, the model's alias, the unit's allowed
    additions, and 127.0.0.1 in place of the release's 0.0.0.0."""
    args = [a.replace("@MODEL@", unit["model"]) for a in plan["server"]["args"]]
    args[args.index("-m") + 1] = os.path.join(plan["models_dir"], unit["model"] + ".gguf")
    if "--host" in args:
        args[args.index("--host") + 1] = "127.0.0.1"
    return args + unit.get("server_extra_args", [])


def up(proc, base, wait):
    """True once the server answers its /health; False when it exited or did
    not answer in wait seconds."""
    t0 = time.time()
    while time.time() - t0 < wait and proc.poll() is None:
        try:
            urllib.request.urlopen(base + "/health", timeout=2)
            return True
        except Exception:
            time.sleep(0.5)
    return False


def stop(proc):
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(30)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def serve(plan, args, log, home):
    return subprocess.Popen([plan["server"]["binary"]] + args, stdout=log, stderr=subprocess.STDOUT, cwd=home,
                            env={"PATH": "/usr/bin:/bin", "HOME": home, "TMPDIR": home})


def of_thinking(plan):
    return os.path.dirname(plan.get("rule", "")) == "mac-questions"


def plain_answer(plan, unit, base):
    """How the server that is up answers one plain question: the characters it
    gives as thinking, whether a thought was left in the answer itself, and the
    tokens of both. The manifest keeps these, not the words."""
    with open(rs.rule_file(plan), encoding="utf-8") as f:
        body = dict(PLAIN, model=unit["model"], max_tokens=json.load(f)["max_tokens"])
    try:
        with urllib.request.urlopen(urllib.request.Request(base + "/v1/chat/completions", data=json.dumps(body).encode(),
                                                           headers={"Content-Type": "application/json"}), timeout=PLAIN_S) as r:
            got = json.loads(r.read())
        said = got["choices"][0]["message"]
        return {"thinking_characters": len((said.get("reasoning_content") or "").strip()),
                "thinking_in_the_answer": "<think>" in (said.get("content") or ""),
                "tokens": (got.get("timings") or {}).get("predicted_n")}
    except (OSError, ValueError, LookupError) as e:
        return {"failed": type(e).__name__}


def thinking_wrong(plan, args, udir, answer):
    """Why this is not the side of the question the plan names, or None: found
    out now, and not by the recomputation after the hours the series takes. The
    log says how the server fills the model's template, the answer whether the
    model then thought."""
    want = args[args.index("--reasoning") + 1]
    if answer.get("failed"):
        return "the server did not answer a plain question: " + answer["failed"]
    if answer["thinking_in_the_answer"]:
        return "the server leaves the model's thinking in its answer"
    if (answer["thinking_characters"] > 0) != (want == "on"):
        return "the plan says thinking is %s, and the model %s" % (want, "thought" if answer["thinking_characters"] else "did not think")
    r = rs.run([sys.executable, "-I", os.path.join(ROOT, "scripts", "mac_questions.py"), "thought", udir, want],
               env=dict(os.environ, BOUNDARY=plan["flagship"]["dir"]))
    return None if r.returncode == 0 else (r.stdout + r.stderr).strip()[-300:]


def settings_run(plan, unit, args, base, udir, home, m):
    """The server started as it will be for the measurement, but talkative, and
    stopped once it is ready: why that failed, or None."""
    with open(os.path.join(udir, "server-settings.log"), "w") as log:
        proc = serve(plan, args + rs.TALKATIVE, log, home)
        try:
            if not up(proc, base, int(plan["server"].get("ready_timeout_s", 900))):
                return "the talkative server was not ready"
            if of_thinking(plan):
                m["plain_answer"] = plain_answer(plan, unit, base)
        finally:
            stop(proc)
    why = thinking_wrong(plan, args, udir, m["plain_answer"]) if of_thinking(plan) else None
    if why:
        return why
    return rs.settings_check(plan, udir)


def embed_args(plan):
    """The release's arguments for its embedding model, with the file's own
    path, this Mac's own address and a port of its own."""
    args = list(plan["embed"]["args"])
    args[args.index("-m") + 1] = plan["embed"]["file"]
    args[args.index("--host") + 1] = "127.0.0.1"
    args[args.index("--port") + 1] = plan["embed"]["port"]
    return args


def evals_run(plan, unit, udir, base, home, m):
    """The release's planted instructions put to the server that is up."""
    args = embed_args(plan)
    embed = "http://127.0.0.1:" + plan["embed"]["port"]
    with open(os.path.join(udir, "embed.log"), "w") as log:
        proc = serve(plan, args, log, home)
        try:
            if not up(proc, embed, 120):
                m["failed"] = "the embedding model's server did not start"
                return m
            m["embed_args"] = args
            limit = rs.evals_deadline(unit)
            env = {"PATH": "/usr/bin:/bin", "HOME": home, "TMPDIR": home, "FLAGSHIP": plan["flagship"]["dir"],
                   "RULE": rs.rule_file(plan), "DEADLINE_S": str(limit)}
            r = rs.run([plan["client"]["python"], "-I", os.path.join(ROOT, "metal-cuda", "bench.py"), "run", base,
                        unit["model"], embed, udir], env=env, cwd=home, timeout=limit + rs.GRACE_S)
        finally:
            stop(proc)
    m["client_exit"] = r.returncode
    with open(os.path.join(udir, "client.log"), "w") as f:
        f.write(r.stdout + r.stderr)
    if r.returncode != 0:
        m["failed"] = "the evals did not finish"
    elif not rs.evals_check(plan, udir):
        m["failed"] = "the evals' records are not whole"
    else:
        m["ended"] = rs.utc()
    return m


def unit_run(plan, unit, udir):
    m = {"unit": unit, "started": rs.utc(), "server_build": plan["server"].get("build"),
         "host": "127.0.0.1 in place of the release's 0.0.0.0 (ADR 5)"}
    args = local_args(plan, unit)
    port = args[args.index("--port") + 1] if "--port" in args else "8080"
    base = "http://127.0.0.1:%s" % port
    home = tempfile.mkdtemp(prefix="mac-series-")
    sampler = Sampler(os.path.join(udir, "gpu-samples.csv"))
    sampler.start()
    log = open(os.path.join(udir, "server.log"), "w")
    proc = None
    try:
        if unit.get("evals"):
            m["failed"] = settings_run(plan, unit, args, base, udir, home, m)
            if m["failed"]:
                return m
            del m["failed"]
        t0 = time.time()
        try:
            proc = subprocess.Popen([plan["server"]["binary"]] + args, stdout=log, stderr=subprocess.STDOUT,
                                    cwd=home, env={"PATH": "/usr/bin:/bin", "HOME": home, "TMPDIR": home})
        except OSError as e:
            m["failed"] = "the server did not start: %s" % e
            return m
        sampler.pid = proc.pid
        m["server_args"] = args
        wait, ready = int(plan["server"].get("ready_timeout_s", 900)), False
        while time.time() - t0 < wait and proc.poll() is None:
            try:
                urllib.request.urlopen(base + "/health", timeout=2)
                ready = True
                break
            except Exception:
                time.sleep(0.5)
        m["time_to_ready_s"] = round(time.time() - t0, 1)
        if not ready:
            m["failed"] = ("the server exited with code %s before it was ready" % proc.returncode
                           if proc.poll() is not None else "the server was not ready in %d s" % wait)
            return m
        if unit.get("evals"):
            return evals_run(plan, unit, udir, base, home, m)
        env = {"PATH": "/usr/bin:/bin", "HOME": home, "TMPDIR": home, "FLAGSHIP": plan["flagship"]["dir"],
               "MODEL": unit["model"], "SLOTS": str(unit.get("slots", 8)), "THREADS": str(unit.get("threads", 0)),
               "ACCELERATOR": plan["accelerator"], "MIN_SECONDS": str(unit.get("min_seconds", 30))}
        r = rs.run([plan["client"]["python"], "-I", os.path.join(ROOT, "loadgen", "calls.py"), "run", base,
                    os.path.join(udir, "capacity.json"), ",".join(map(str, unit["levels"])),
                    os.path.join(udir, "calls.jsonl")], env=env, cwd=home, timeout=rs.levels_deadline(unit))
        m["client_exit"] = r.returncode
        with open(os.path.join(udir, "client.log"), "w") as f:
            f.write(r.stdout + r.stderr)
        if r.returncode != 0:
            m["failed"] = "the load generator did not finish"
            return m
        rc = rs.run([sys.executable, "-I", os.path.join(ROOT, "scripts", "recompute.py"), "check",
                     os.path.join(udir, "capacity.json"), os.path.join(udir, "calls.jsonl")],
                    env=dict(os.environ, FLAGSHIP=plan["flagship"]["dir"]))
        with open(os.path.join(udir, "recompute.txt"), "w") as f:
            f.write(rc.stdout + rc.stderr)
        if rc.returncode != 0:
            m["failed"] = "the levels do not follow from their call records"
            return m
        start = json.loads(open(os.path.join(udir, "calls.jsonl")).readline())
        m["requests"], m["requests_sha256"] = start.get("requests"), start.get("requests_sha256")
        m["ended"] = rs.utc()
        return m
    finally:
        stop(proc)
        log.close()
        sampler.stop.set()
        sampler.join(5)
        m["readings_given"] = sorted(sampler.seen)
        m["battery"] = battery_summary(sampler.battery)
        if proc is not None:
            m["server_exit"] = proc.returncode
        shutil.rmtree(home, ignore_errors=True)


# What a trial was measured with: this runner, the one it imports, and every
# file under ROOT that it runs. tests/series_stop.py finds each file the runner
# names by path and checks that a change to it asks for another trial.
TRIAL_CODE = (("mac", "run_series.py"), ("workstation", "run_series.py"), ("metal-cuda", "bench.py"),
              ("scripts", "metal_cuda.py"), ("scripts", "line2.py"), ("scripts", "mac_questions.py"),
              ("scripts", "recompute.py"), ("loadgen", "calls.py"))


def trial_refused(plan, out, inv):
    """A plan may name a trial: a plan of its own, run whole before it (ADR 7).
    Why the series may not start, or None. The trial's records stay beside OUT,
    in a directory named by what they were measured with, so that a change of
    the code asks for another trial. Nothing copies them from there: the
    series says only that there was one."""
    if not plan.get("trial"):
        return None
    path = os.path.join(ROOT, plan["trial"])
    trial = json.load(open(path, encoding="utf-8"))
    used = [path, rs.rule_file(trial)] + [os.path.join(ROOT, *f) for f in TRIAL_CODE]
    key = hashlib.sha256("".join(map(rs.sha256, used)).encode()).hexdigest()[:12]
    where = os.path.join(os.path.dirname(os.path.abspath(out)), "trial-" + key)
    r = rs.run([sys.executable, "-I", os.path.abspath(__file__), path, where], timeout=3600)
    whole = r.returncode == 0 and all(os.path.isfile(os.path.join(where, "units", u["id"], "done")) for u in trial["units"])
    inv["trial"] = {"plan": plan["trial"], "plan_sha256": rs.sha256(path), "state": "whole" if whole else "not whole"}
    return None if whole else "its trial is not whole: " + ((r.stdout + r.stderr).strip().splitlines() or ["no answer"])[-1][-300:]


def main(argv):
    if len(argv) < 2:
        sys.exit(__doc__)
    plan_path, out = argv[0], argv[1]
    plan = json.load(open(plan_path, encoding="utf-8"))
    os.makedirs(os.path.join(out, "units"), exist_ok=True)
    spath = os.path.join(out, "series.json")
    series = json.load(open(spath)) if os.path.exists(spath) else {"plan_sha256": rs.sha256(plan_path), "invocations": []}
    if series["plan_sha256"] != rs.sha256(plan_path):
        sys.exit("OUT holds a series of another plan: start a new OUT")
    inv = {"started": rs.utc(), "interrupted_units": [], "units": {}}
    series["invocations"].append(inv)
    why, pre = rs.extra_args_refused(plan) or trial_refused(plan, out, inv), {}
    if not why:
        test = os.environ.get("MAC_SERIES_TEST")
        pre, why = preflight(plan, test)
        if test:
            pre["test"] = test
    inv["preflight"] = pre
    first = next((i["preflight"]["conditions"] for i in series["invocations"][:-1]
                  if i.get("preflight", {}).get("conditions")), None)
    if not why and first is not None and first != pre["conditions"]:
        why = ("the series' conditions changed since it began (%s): its units would not be one series; start a new OUT"
               % ", ".join(k for k in sorted(first) if first[k] != pre["conditions"].get(k)))
    if why:
        inv["refused"] = why
        rs.write_json(spath, series)
        print("REFUSED  " + why)
        return 1
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    done_sums = series.setdefault("done_sums", {})
    ids = {u["id"] for u in plan["units"]}
    for name in sorted(os.listdir(os.path.join(out, "units"))):
        full = os.path.join(out, "units", name)
        if name.endswith(".partial") and name[:-len(".partial")] in ids:
            uid = name[:-len(".partial")]
            inv["interrupted_units"].append(uid)
            os.replace(full, os.path.join(out, "units", "%s.interrupted-%s" % (uid, stamp)))
        elif name in ids and os.path.exists(os.path.join(full, "done")) and not rs.holds(full, done_sums.get(name)):
            inv.setdefault("damaged_units", []).append(name)
            os.replace(full, os.path.join(out, "units", "%s.damaged-%s" % (name, stamp)))
            done_sums.pop(name, None)
    failed = 0
    for unit in plan["units"]:
        uid = unit["id"]
        final = os.path.join(out, "units", uid)
        if os.path.exists(os.path.join(final, "done")):
            inv["units"][uid] = "done before"
            continue
        # The Mac is asked again before each unit: a unit is not measured on a
        # battery, in Low Power Mode or beside other work that began meanwhile.
        # The one-minute load still holds the unit before it for a while, so a
        # Mac that is only not quiet yet is given time to settle.
        test = os.environ.get("MAC_SERIES_TEST")
        (st, why), waited = wait_quiet(lambda: mac_state(plan, test), max_wait(plan, test), 15, time.sleep)
        st["waited_s"] = waited
        if why:
            inv["units"][uid] = "skipped: " + why
            continue
        partial = final + ".partial"
        os.makedirs(partial)
        rs.write_json(spath, series)
        m = unit_run(plan, unit, partial)
        m["preflight_at"], m["mac"] = pre["at"], st
        rs.write_json(os.path.join(partial, "manifest.json"), m)
        names = sorted(n for n in os.listdir(partial) if n != "SHA256SUMS")
        strays = [n for n in names if n not in rs.UNIT_FILES or not rs.SAFE_NAME.fullmatch(n)
                  or os.path.islink(os.path.join(partial, n)) or not os.path.isfile(os.path.join(partial, n))]
        if not m.get("failed") and strays:
            m["failed"] = "the unit holds %d file(s) it does not make" % len(strays)
        if m.get("failed"):
            failed += 1
            inv["units"][uid] = "failed: " + m["failed"]
            os.replace(partial, final + ".failed-" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))
            continue
        with open(os.path.join(partial, "SHA256SUMS"), "w") as f:
            f.write("".join("%s  %s\n" % (rs.sha256(os.path.join(partial, n)), n) for n in names))
            f.flush()
            os.fsync(f.fileno())
        rs.fsync_tree(partial)
        os.replace(partial, final)
        with open(os.path.join(final, "done"), "w") as f:
            os.fsync(f.fileno())
        rs.fsync_tree(final)
        rs.fsync_tree(os.path.dirname(final))
        done_sums[uid] = rs.sha256(os.path.join(final, "SHA256SUMS"))
        inv["units"][uid] = "done"
        rs.write_json(spath, series)
    inv["ended"] = rs.utc()
    rs.write_json(spath, series)
    for uid, state in inv["units"].items():
        print("%s  %s: %s" % ("PASS" if state.startswith("done") else "FAIL" if state.startswith("failed") else "SKIP",
                              uid, state))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
