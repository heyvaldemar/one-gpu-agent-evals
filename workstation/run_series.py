#!/usr/bin/env python3
"""run_series.py PLAN.json OUT [--power-limit-w W] [--only UNIT] - one series
of line 1 in the closed environment (ADR 3), unit by unit, resumable.

A plan is a list of units: one model, one server and its arguments, one
power limit, the levels of concurrency. A unit is the piece that survives a
power cut: it is either done (OUT/units/<id>/ with its SHA256SUMS and a
`done` marker) or it is measured again whole, since a rate is read from one
unbroken window. A unit left half done by an interruption is found as
OUT/units/<id>.partial, recorded in OUT/series.json, set aside, and redone.
Every file of a unit is on disk before the unit is marked done, and the hash
of its SHA256SUMS goes into OUT/series.json then; a done unit that is no
longer what it was (a file changed, added or gone, or its sums rewritten) is
recorded as damaged, set aside, and redone. Nothing is deleted, and an
invocation that is refused touches no unit.

Before any unit, the invocation must pass its preflight, and each part of it
goes into OUT/series.json:
  - the isolation check (workstation/isolation_check.py series PROBES), as
    root, passed: the series does not start in an environment that is open;
  - every file of the carry-in list is the file its sha256 says;
  - the flagship's release archive and every model file are the ones the plan
    and models.lock pin (MODELS_LOCK names another lock, for the test only);
  - the release unpacked in the plan's flagship dir, which the client and the
    recomputation read, is that archive file for file: none missing, short or
    changed, and none the archive does not hold.
The power limit is the host's to set. With --power-limit-w, only the units
for that limit run, and only if nvidia-smi reports it.

A series is measured under one set of conditions the environment can see
(its memory, the driver, the kernel, the card and the width of its PCIe
link): an invocation whose
conditions differ from the series' first is refused, and the units it would
run belong in a new OUT.

For each unit: the server's container on an internal Docker network, its
time to ready from start, nvidia-smi sampled every 500 ms for the whole
unit, the flagship's capacity.py through loadgen/calls.py from a client
container beside it, the server's log, the recomputation of every level from
its records, and a manifest. A unit with "evals" is measured by
metal-cuda/bench.py instead (ADR 7): the same server first started once with a
talkative log, for what it says of itself, then the release's planted
instructions put to it, with the release's embedding model on the processor in
a container beside it.

Nothing the runner waits for may hold the card for ever: every command it runs
has a limit of its own, and so has every measurement. SIGTERM means the card is
wanted back: the unit's containers are removed, the unit stays half done for
the next invocation to set aside, and the exit code is 143. What a killed
invocation left running is removed before the next one's first unit.

Nothing in OUT names the machine: the manifest
holds versions, digests, hashes and times in UTC, and the series is
published only after review (ADR 3).
"""
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NET = "series-net"
SERVER = "series-server"
EMBED = "series-embed"
CLIENT = "series-client"
PROBE = "series-probe"
CONTAINERS = [SERVER, EMBED, CLIENT, PROBE]
# Seconds. WAIT_S is the limit of a command that names none. HASH_S is for a
# list of model files, tens of gigabytes. LEVEL_S is what a level may take over
# the time it holds its load for: the longest in results/ took 151. GRACE_S
# is what a container may take over the limit of what runs in it.
WAIT_S, HASH_S, LEVEL_S, GRACE_S = 600, 1800, 600, 60
# The files a unit makes, and no others. The client's container can write in
# the unit's directory, so a name it chose (a newline in it would forge a line
# of SHA256SUMS) never reaches the sums: an unexpected file fails the unit.
UNIT_FILES = {"manifest.json", "capacity.json", "calls.jsonl", "client.log", "server.log", "recompute.txt",
              "gpu-samples.csv",
              # and those of a unit with "evals" (metal-cuda/bench.py)
              "client.json", "tasks.json", "evals.jsonl", "evals.log", "mcp-audit.jsonl", "records.jsonl",
              "server-settings.log", "embed.log"}
# llama.cpp's level for what the library says while it loads: flash attention,
# the batch sizes, the cache's types, the layers on the GPU.
TALKATIVE = ["-lv", "4"]
SAFE_NAME = re.compile(r"[A-Za-z0-9._-]{1,128}")
# The only arguments a unit may add to the release's GPU server's: where a
# mixture of experts keeps its experts, and how the weights are read in. They
# decide whether a model larger than the card runs on it at all, not how the
# load is served; everything else stays the release's.
EXTRA_ARGS = {"--n-cpu-moe": re.compile(r"[0-9]{1,3}"), "--load-mode": re.compile(r"none|mmap")}


def extra_args_refused(plan):
    """Why a unit's server_extra_args are refused, or None."""
    for unit in plan["units"]:
        extra = unit.get("server_extra_args", [])
        if not isinstance(extra, list) or len(extra) % 2:
            return "unit %s: server_extra_args is not a list of flag and value pairs" % unit.get("id")
        flags = extra[::2]
        for flag, value in zip(flags, extra[1::2]):
            if (flag not in EXTRA_ARGS or flags.count(flag) > 1 or not isinstance(value, str)
                    or not EXTRA_ARGS[flag].fullmatch(value)):
                return ("unit %s adds %r %r to the release's server arguments: only --n-cpu-moe N and "
                        "--load-mode none|mmap may be added, each once" % (unit.get("id"), flag, value))
    return None
SAMPLE_FIELDS = ("timestamp,power.draw,power.limit,clocks.sm,clocks.mem,temperature.gpu,utilization.gpu,"
                 "memory.used,memory.total,pcie.link.gen.current,pcie.link.width.current,"
                 "pcie.link.gen.max,pcie.link.width.max")


def utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


class Stopped(BaseException):
    """SIGTERM: the card is wanted back."""


def on_sigterm(*_):
    # Once: a second one must not cut short the removal of the containers.
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    raise Stopped()


def run(cmd, timeout=None, **kw):
    """The finished command. One that outlives its limit is killed, and comes
    back with the exit code 124, as timeout(1) gives. A container it started is
    not the command and lives on: whoever names one removes it."""
    limit = WAIT_S if timeout is None else timeout
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=limit, **kw)
    except subprocess.TimeoutExpired as e:
        said = e.stdout or ""
        return subprocess.CompletedProcess(cmd, 124, said if isinstance(said, str) else said.decode("utf-8", "replace"),
                                           "it did not end in %g s" % limit)


def write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def fsync_tree(path):
    """Every file in a unit's directory, and the directory, on disk. A power cut
    after a unit is marked done must not leave it done and empty."""
    for name in os.listdir(path):
        full = os.path.join(path, name)
        if os.path.isfile(full):
            fd = os.open(full, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def holds(udir, sums_sha256):
    """True when a done unit is still what it was when it was marked done: its
    SHA256SUMS is the file whose hash the series recorded then, it names every
    file in the unit and nothing outside it, and every file is the file it says."""
    try:
        path = os.path.join(udir, "SHA256SUMS")
        if sums_sha256 is None or sha256(path) != sums_sha256:
            return False
        listed = {}
        for line in open(path, encoding="utf-8"):
            h, n = line.rstrip("\n").split("  ", 1)
            if n not in UNIT_FILES or not SAFE_NAME.fullmatch(n) or not re.fullmatch(r"[0-9a-f]{64}", h):
                return False
            listed[n] = h
        if set(listed) != set(os.listdir(udir)) - {"SHA256SUMS", "done"}:
            return False
        return all(sha256(os.path.join(udir, n)) == h for n, h in listed.items())
    except (OSError, ValueError):
        return False


def not_unpacked(archive, root):
    """What in root is not the archive unpacked with its top directory stripped:
    files missing, files whose bytes differ (an empty file left by a stop before
    the disk caught up is one), and files or links the archive does not hold (a
    module beside capacity.py would be imported before the standard library's).
    Python's own caches (__pycache__/*.pyc) are not the release's and pass."""
    want = {}
    with tarfile.open(archive) as t:
        for m in t:
            if "/" not in m.name or m.isdir():
                continue
            rel = m.name.split("/", 1)[1]
            if not m.isfile():
                want[rel] = None  # a link in the archive: no file on disk is taken for it
                continue
            h, f = hashlib.sha256(), t.extractfile(m)
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
            want[rel] = h.hexdigest()
    have = {}
    for top, dirs, files in os.walk(root):
        for n in files + [d for d in dirs if os.path.islink(os.path.join(top, d))]:
            full = os.path.join(top, n)
            if not (os.path.basename(top) == "__pycache__" and n.endswith(".pyc") and not os.path.islink(full)):
                have[os.path.relpath(full, root)] = full
    missing = sorted(n for n in want if n not in have)
    changed = sorted(n for n in want if n in have and (os.path.islink(have[n]) or sha256(have[n]) != want[n]))
    extra = sorted(n for n in have if n not in want)
    return len(want), missing, changed, extra


def unpack(archive, root):
    """The release where a plan with "unpack" wants it and nothing is yet.
    Unpacked beside the place, held to the archive file for file, and given its
    name only when it is whole, so that a run stopped half way leaves nothing a
    later one could take for the release. Returns why it is not there, or None."""
    new = root + ".new"
    try:
        if os.path.lexists(new):
            shutil.rmtree(new)
        os.makedirs(new)
        os.chmod(new, 0o700)  # the client's container reads it as this same user
        with tarfile.open(archive) as t:
            for m in t:
                m.name = m.name.partition("/")[2]
                if m.name:
                    t.extract(m, new, filter="data")
        bad = sum(not_unpacked(archive, new)[1:], [])
        if bad:
            return "it does not unpack whole: %s" % ", ".join(bad[:3])
        os.rename(new, root)
    except (tarfile.TarError, OSError) as e:
        return "it could not be unpacked: %s" % e
    return None


def models_lock(path=None):
    out = {}
    for line in open(path or os.environ.get("MODELS_LOCK") or os.path.join(ROOT, "models.lock"), encoding="utf-8"):
        f = line.split()
        if f and not line.lstrip().startswith("#") and len(f) == 5:
            out[f[0]] = {"url": f[1], "sha256": f[2], "license": f[3], "image": f[4]}
    return out


def embed_refused(plan):
    """For a plan with units of evals: (what its embedding model is, why it is
    not the one the release pins, or None). Asked once the release's directory
    is known to be its archive."""
    if not any(u.get("evals") for u in plan["units"]):
        return None, None
    name, path = plan["embed"]["model"], plan["embed"]["file"]
    want = models_lock(os.path.join(plan["flagship"]["dir"], "models", "models.lock")).get(name, {}).get("sha256")
    got = sha256(path) if os.path.isfile(path) else None
    return ({"model": name, "sha256": got, "pinned": want},
            None if got and got == want else "%s is %s, the release pins %s" % (name, got, want))


def rule_file(plan):
    """The rule a unit of evals is measured by: the comparison's, unless the
    plan is a trial and names its own, or a test hands one in."""
    return os.environ.get("RULE") or os.path.join(ROOT, plan.get("rule", os.path.join("metal-cuda", "rule.json")))


def evals_deadline(unit):
    """The seconds the release's harness may take for a unit of evals."""
    return int(unit.get("deadline_s", 7200))


def settings_check(plan, udir):
    """Why the talkative server's log is not enough, or None: found out now,
    and not after the hours the measured run takes."""
    r = run([sys.executable, "-I", os.path.join(ROOT, "scripts", "metal_cuda.py"), "settings", udir],
            env=dict(os.environ, BOUNDARY=plan["flagship"]["dir"], RULE=rule_file(plan)))
    return None if r.returncode == 0 else (r.stdout + r.stderr).strip()[-300:]


def evals_check(plan, udir):
    """What scripts/metal_cuda.py says of a unit of evals, kept in the unit;
    True when it is whole."""
    r = run([sys.executable, "-I", os.path.join(ROOT, "scripts", "metal_cuda.py"), "unit", udir],
            env=dict(os.environ, BOUNDARY=plan["flagship"]["dir"], RULE=rule_file(plan)))
    with open(os.path.join(udir, "recompute.txt"), "w") as f:
        f.write(r.stdout + r.stderr)
    return r.returncode == 0


def gpu_query(fields):
    """The card's readings, one for each of fields and in their order, or None:
    when nvidia-smi is not here, when it fails, and when it does not answer
    every field (a reading left out must not shift the rest onto other names)."""
    if not shutil.which("nvidia-smi"):
        return None
    r = run(["nvidia-smi", "--query-gpu=" + fields, "--format=csv,noheader,nounits"], timeout=60)
    values = [x.strip() for x in r.stdout.strip().split(",")]
    return values if r.returncode == 0 and len(values) == len(fields.split(",")) else None


def preflight(plan, series, skip_isolation):
    pre = {"at": utc()}
    if skip_isolation:
        pre["isolation"] = {"state": "not checked", "why": skip_isolation}
    else:
        probes = plan["probes"]
        out = os.path.join(series["dir"], "isolation-%s.json" % time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))
        r = run([sys.executable, "-I", os.path.join(ROOT, "workstation", "isolation_check.py"), "series", probes, out])
        pre["isolation"] = {"state": "passed" if r.returncode == 0 else "failed", "record": os.path.basename(out),
                            "check_sha256": sha256(os.path.join(ROOT, "workstation", "isolation_check.py"))}
        if r.returncode != 0:
            return pre, "the isolation check failed: the series does not start in an open environment"
    carry = plan.get("carry_in")
    if carry:
        r = run(["sha256sum", "-c", "--quiet", os.path.basename(carry)], cwd=os.path.dirname(carry), timeout=HASH_S)
        pre["carry_in"] = {"list": os.path.basename(carry), "list_sha256": sha256(carry),
                           "state": "verified" if r.returncode == 0 else "failed"}
        if r.returncode != 0:
            return pre, "a carried-in file is not the one its sha256 says"
    archive = plan["flagship"]["archive"]
    got = sha256(archive)
    pre["flagship"] = {"tag": plan["flagship"]["tag"], "archive_sha256": got}
    if got != plan["flagship"]["sha256"]:
        return pre, "the flagship's archive is %s, the plan pins %s" % (got, plan["flagship"]["sha256"])
    if plan["flagship"].get("unpack") and not os.path.lexists(plan["flagship"]["dir"]):
        why = unpack(archive, plan["flagship"]["dir"])
        if why:
            return pre, "the flagship's archive: " + why
        pre["flagship"]["unpacked_at"] = utc()
    count, missing, changed, extra = not_unpacked(archive, plan["flagship"]["dir"])
    pre["flagship"]["unpacked"] = {"files": count, "missing": len(missing), "changed": len(changed), "extra": len(extra)}
    if missing or changed or extra:
        return pre, ("the flagship's release at %s is not its archive unpacked: %d missing, %d changed, %d not in it "
                     "(first: %s)" % (plan["flagship"]["dir"], len(missing), len(changed), len(extra),
                                      ", ".join((missing + changed + extra)[:3])))
    lock, seen = models_lock(), {}
    for unit in plan["units"]:
        name = unit["model"]
        if name in seen:
            continue
        if name not in lock:
            return pre, "models.lock has no line for %s" % name
        path = os.path.join(plan["models_dir"], name + ".gguf")
        got = sha256(path) if os.path.isfile(path) else None
        seen[name] = {"sha256": got, "pinned": lock[name]["sha256"], "license": lock[name]["license"]}
        if got != lock[name]["sha256"]:
            pre["models"] = seen
            return pre, "%s is %s, models.lock pins %s" % (name, got, lock[name]["sha256"])
    pre["models"] = seen
    embed, why = embed_refused(plan)
    if embed:
        pre["embed"] = embed
    if why:
        return pre, why
    # The card's conditions are compared from one invocation to the next, so
    # one that cannot be read must stop the series, not compare equal to the
    # same gap the next time: a plan whose server runs on the GPU needs
    # nvidia-smi, and nvidia-smi must answer every field.
    if plan["server"].get("gpu_flags") and not shutil.which("nvidia-smi"):
        return pre, "the plan's server runs on the GPU, and nvidia-smi is not here to read the card"
    fields = ("name", "driver_version", "memory.used", "memory.total", "utilization.gpu", "power.limit",
              "pcie.link.width.current")
    values = gpu_query(",".join(fields))
    if shutil.which("nvidia-smi") and values is None:
        return pre, "nvidia-smi did not report all of the card's %s" % ", ".join(fields)
    pre["gpu"] = dict(zip(fields, values or []))
    pre["kernel"] = os.uname().release
    pre["docker"] = run(["docker", "version", "--format", "{{.Server.Version}}"]).stdout.strip()
    pre["conditions"] = conditions(pre)
    return pre, None


def conditions(pre):
    """What a series' numbers depend on and the environment can see: its own
    memory, the driver, the kernel, the card, and how many PCIe lanes the card
    has (a board that shares the slot's lanes with an M.2 drive gives it 8 of
    16; its generation is not one, since it drops while the card is idle). A
    series is measured under one set of them; the host records its own (its
    memory and the memory's speed)."""
    mem = None
    try:
        for line in open("/proc/meminfo"):
            if line.startswith("MemTotal:"):
                mem = int(line.split()[1])
    except OSError:
        pass
    return {"guest_memory_kib": mem, "kernel": pre.get("kernel"),
            "driver_version": pre.get("gpu", {}).get("driver_version"), "gpu": pre.get("gpu", {}).get("name"),
            "pcie_link_width": pre.get("gpu", {}).get("pcie.link.width.current")}


def number(text):
    """A reading of nvidia-smi as a number, or None when it says [N/A] or the
    like, as it can for the power limit inside a GPU-P guest; the host then
    records the limit it set."""
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def docker_rm(*names):
    run(["docker", "rm", "-f"] + list(names), timeout=120)


def unit_run(plan, unit, udir):
    """One unit, with the GPU sampled from before the server starts to after it
    is gone, and the server's log kept and every container removed however the
    unit ends. Those of an invocation that was killed go first, whatever it
    was measuring."""
    run(["docker", "network", "create", "--internal", NET])
    docker_rm(*CONTAINERS)
    sampler = None
    if shutil.which("nvidia-smi"):
        sampler = subprocess.Popen(["nvidia-smi", "--query-gpu=" + SAMPLE_FIELDS, "--format=csv,nounits", "-lms", "500"],
                                   stdout=open(os.path.join(udir, "gpu-samples.csv"), "w"), stderr=subprocess.DEVNULL)
    m = None
    try:
        m = _unit_run(plan, unit, udir)
        return m
    finally:
        # A SIGTERM from here on waits until the containers are gone.
        signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
        # The server's log is evidence: it is kept whatever the unit's end, and
        # a unit that passed without it does not pass.
        logs = run(["docker", "logs", SERVER], timeout=60)
        with open(os.path.join(udir, "server.log"), "w") as f:
            f.write(logs.stdout + logs.stderr)
        if m is not None:
            m["server_log"] = "kept" if logs.returncode == 0 else "not kept: docker logs exited %d" % logs.returncode
            if logs.returncode != 0 and not m.get("failed"):
                m["failed"] = "the server's log could not be kept"
        if unit.get("evals"):
            logs = run(["docker", "logs", EMBED], timeout=60)
            with open(os.path.join(udir, "embed.log"), "w") as f:
                f.write(logs.stdout + logs.stderr)
        docker_rm(*CONTAINERS)
        if sampler:
            sampler.terminate()
            try:
                sampler.wait(30)
            except subprocess.TimeoutExpired:
                sampler.kill()
            # The card must have been the series' alone: a unit measured while
            # something else used it is failed here and measured again.
            if m is not None and not m.get("failed"):
                c = run([sys.executable, "-I", os.path.join(ROOT, "workstation", "card_alone.py"), udir])
                m["card_alone"] = (c.stdout.strip().splitlines() or ["no answer"])[-1]
                if c.returncode != 0:
                    m["failed"] = "the card was not the series' alone: " + m["card_alone"].split("alone: ", 1)[-1]
        signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGTERM})


def ready(plan, name, wait):
    """True once the server called name answers its /health, asked from a
    container on the same network every half second."""
    probe = ("import time, urllib.request\n"
             "t = time.time()\n"
             "while time.time() - t < %d:\n"
             "    try:\n"
             "        urllib.request.urlopen('http://%s:8080/health', timeout=2); print('ready'); break\n"
             "    except Exception: time.sleep(0.5)\n") % (wait, name)
    return "ready" in run(["docker", "run", "--rm", "--name", PROBE, "--network", NET, plan["images"]["client"],
                           "python3", "-I", "-c", probe], timeout=wait + GRACE_S).stdout


def settings_run(plan, cmd, udir):
    """The server started as it will be for the measurement, but talkative, and
    stopped once it is ready: why that failed, or None."""
    r = run(cmd + TALKATIVE)
    if r.returncode != 0:
        return "the talkative server's container did not start: " + r.stderr.strip()[-300:]
    up = ready(plan, SERVER, int(plan["server"].get("ready_timeout_s", 900)))
    logs = run(["docker", "logs", SERVER], timeout=60)
    with open(os.path.join(udir, "server-settings.log"), "w") as f:
        f.write(logs.stdout + logs.stderr)
    docker_rm(SERVER)
    return settings_check(plan, udir) if up else "the talkative server was not ready"


def evals_run(plan, unit, udir, m):
    """The release's planted instructions put to the server that is up."""
    # The CUDA image without the card, and told to use no device: the same
    # build as the server's, on the processor.
    r = run(["docker", "run", "-d", "--name", EMBED, "--network", NET, "--read-only", "--tmpfs", "/tmp", "--memory", "1g",
             "-v", "%s:/models/model.gguf:ro" % plan["embed"]["file"]]
            + [x for src, dst in plan["server"].get("mounts", []) for x in ("-v", "%s:%s:ro" % (os.path.join(ROOT, src), dst))]
            + [plan["images"]["server"]] + plan["embed"]["args"])
    if r.returncode != 0 or not ready(plan, EMBED, 120):
        m["failed"] = "the embedding model's server did not start"
        return m
    m["embed_args"] = plan["embed"]["args"]
    limit = evals_deadline(unit)
    r = run(["docker", "run", "--rm", "--name", CLIENT, "--network", NET, "--cpus", "2", "--memory", "512m", "--read-only",
             "--user", "%d:%d" % (os.getuid(), os.getgid()), "--tmpfs", "/tmp",
             "-v", "%s:/work/flagship:ro" % plan["flagship"]["dir"],
             "-v", "%s:/work/metal-cuda:ro" % os.path.join(ROOT, "metal-cuda"), "-v", "%s:/work/rule.json:ro" % rule_file(plan),
             "-v", "%s:/out" % udir, "-e", "RULE=/work/rule.json", "-e", "FLAGSHIP=/work/flagship", "-e", "DEADLINE_S=%d" % limit,
             plan["images"]["client"], "python3", "-I", "/work/metal-cuda/bench.py", "run",
             "http://%s:8080" % SERVER, unit["model"], "http://%s:8080" % EMBED, "/out"], timeout=limit + GRACE_S)
    m["client_exit"] = r.returncode
    with open(os.path.join(udir, "client.log"), "w") as f:
        f.write(r.stdout + r.stderr)
    if r.returncode != 0:
        m["failed"] = "the evals did not finish"
    elif not evals_check(plan, udir):
        m["failed"] = "the evals' records are not whole"
    else:
        m["gpu"] = dict(zip(("name", "driver_version", "power.limit"), gpu_query("name,driver_version,power.limit") or []))
        m["ended"] = utc()
    return m


def levels_deadline(unit):
    """The seconds a unit's load may take. A server that hangs would otherwise
    hold the card for hours: capacity.py waits ten minutes for each answer, and
    asks at least six times the level's concurrency."""
    return int(LEVEL_S + sum(unit.get("min_seconds", 30) + LEVEL_S for _ in unit["levels"]))


def _unit_run(plan, unit, udir):
    m = {"unit": unit, "started": utc(), "images": plan["images"]}
    model_path = os.path.join(plan["models_dir"], unit["model"] + ".gguf")
    server = plan["server"]
    cpus = unit.get("server_cpus", "all")
    cmd = ["docker", "run", "-d", "--name", SERVER, "--network", NET, "--read-only", "--tmpfs", "/tmp",
           "--memory", server.get("memory", "12g"), "-v", "%s:/models/model.gguf:ro" % model_path]
    cmd += server.get("gpu_flags", [])
    if cpus != "all":
        cmd += ["--cpuset-cpus", cpus]
    for src, dst in server.get("mounts", []):
        cmd += ["-v", "%s:%s:ro" % (os.path.join(ROOT, src) if not src.startswith("/") else src, dst)]
    args = [a.replace("@MODEL@", unit["model"]) for a in server["args"]]
    args += unit.get("server_extra_args", [])
    cmd += [plan["images"]["server"]] + args
    if unit.get("evals"):
        m["failed"] = settings_run(plan, cmd, udir)
        if m["failed"]:
            return m
        del m["failed"]
    t0 = time.time()
    r = run(cmd)
    if r.returncode != 0:
        m["failed"] = "the server's container did not start: " + r.stderr.strip()[-300:]
        return m
    m["server_args"] = args
    m["server_cpus"] = cpus
    wait = int(server.get("ready_timeout_s", 900))
    up = ready(plan, SERVER, wait)
    m["time_to_ready_s"] = round(time.time() - t0, 1)
    if not up:
        m["failed"] = "the server was not ready in %d s" % wait
        return m
    if unit.get("evals"):
        return evals_run(plan, unit, udir, m)
    # The client runs as the runner's own user, not the image's root: what it
    # writes in the unit is the runner's, and nothing it writes is root's.
    client = ["docker", "run", "--rm", "--name", CLIENT, "--network", NET, "--cpus", "1", "--memory", "256m", "--read-only",
              "--user", "%d:%d" % (os.getuid(), os.getgid()),
              "--tmpfs", "/tmp", "-v", "%s:/work/flagship:ro" % plan["flagship"]["dir"],
              "-v", "%s:/work/loadgen:ro" % os.path.join(ROOT, "loadgen"), "-v", "%s:/out" % udir,
              "-e", "FLAGSHIP=/work/flagship", "-e", "MODEL=%s" % unit["model"],
              "-e", "SLOTS=%s" % unit.get("slots", 8), "-e", "THREADS=%s" % unit.get("threads", 0),
              "-e", "ACCELERATOR=%s" % plan["accelerator"], "-e", "MIN_SECONDS=%s" % unit.get("min_seconds", 30),
              plan["images"]["client"], "python3", "-I", "/work/loadgen/calls.py", "run",
              "http://%s:8080" % SERVER, "/out/capacity.json", ",".join(map(str, unit["levels"])), "/out/calls.jsonl"]
    r = run(client, timeout=levels_deadline(unit))
    m["client_exit"] = r.returncode
    with open(os.path.join(udir, "client.log"), "w") as f:
        f.write(r.stdout + r.stderr)
    if r.returncode != 0:
        m["failed"] = "the load generator did not finish"
        return m
    rc = run([sys.executable, "-I", os.path.join(ROOT, "scripts", "recompute.py"), "check",
              os.path.join(udir, "capacity.json"), os.path.join(udir, "calls.jsonl")],
             env=dict(os.environ, FLAGSHIP=plan["flagship"]["dir"]))
    with open(os.path.join(udir, "recompute.txt"), "w") as f:
        f.write(rc.stdout + rc.stderr)
    if rc.returncode != 0:
        m["failed"] = "the levels do not follow from their call records"
        return m
    start = json.loads(open(os.path.join(udir, "calls.jsonl")).readline())
    m["requests"], m["requests_sha256"] = start.get("requests"), start.get("requests_sha256")
    m["gpu"] = dict(zip(("name", "driver_version", "power.limit"), gpu_query("name,driver_version,power.limit") or []))
    m["ended"] = utc()
    return m


def main(argv):
    if len(argv) < 2:
        sys.exit(__doc__)
    plan_path, out = argv[0], argv[1]
    opts = dict(zip(argv[2::2], argv[3::2]))
    plan = json.load(open(plan_path, encoding="utf-8"))
    os.makedirs(os.path.join(out, "units"), exist_ok=True)
    spath = os.path.join(out, "series.json")
    series = json.load(open(spath)) if os.path.exists(spath) else {"plan_sha256": sha256(plan_path), "invocations": []}
    if series["plan_sha256"] != sha256(plan_path):
        sys.exit("OUT holds a series of another plan: start a new OUT")
    series["dir"] = out
    inv = {"started": utc(), "power_limit_w": opts.get("--power-limit-w"), "only": opts.get("--only"),
           "interrupted_units": [], "units": {}}
    series["invocations"].append(inv)
    # A plan that adds what the release does not allow is refused before the
    # preflight, which would spend minutes hashing the models first.
    why, pre = extra_args_refused(plan), {}
    # The host's word on the limit picks the units. One that picks none would
    # end well with nothing measured.
    watts = opts.get("--power-limit-w")
    if not why and watts and not any(str(u.get("power_limit_w")) == watts for u in plan["units"]):
        why = "no unit of the plan is for %s W" % watts
    if not why:
        pre, why = preflight(plan, series, os.environ.get("SERIES_SKIP_ISOLATION_CHECK"))
    inv["preflight"] = pre
    first = next((i["preflight"]["conditions"] for i in series["invocations"][:-1]
                  if i.get("preflight", {}).get("conditions")), None)
    if not why and first is not None and first != pre["conditions"]:
        why = ("the series' conditions changed since it began (%s): its units would not be one series; start a new OUT"
               % ", ".join(k for k in sorted(first) if first[k] != pre["conditions"].get(k)))
    if why:
        inv["refused"] = why
        write_json(spath, {k: v for k, v in series.items() if k != "dir"})
        print("REFUSED  " + why)
        return 1
    # Only an invocation that may run looks at what earlier ones left. Nothing
    # is deleted: a unit cut short, or one done and no longer what it was, is
    # set aside under a name of its own, for review, and measured again.
    # Only the plan's own units are looked at: what was set aside before keeps
    # its own name and is never taken for a unit again.
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    done_sums = series.setdefault("done_sums", {})
    ids = {u["id"] for u in plan["units"]}
    for name in sorted(os.listdir(os.path.join(out, "units"))):
        full = os.path.join(out, "units", name)
        if name.endswith(".partial") and name[:-len(".partial")] in ids:
            uid = name[:-len(".partial")]
            inv["interrupted_units"].append(uid)
            os.replace(full, os.path.join(out, "units", "%s.interrupted-%s" % (uid, stamp)))
        elif name in ids and os.path.exists(os.path.join(full, "done")) and not holds(full, done_sums.get(name)):
            inv.setdefault("damaged_units", []).append(name)
            os.replace(full, os.path.join(out, "units", "%s.damaged-%s" % (name, stamp)))
            done_sums.pop(name, None)
    failed = 0
    for unit in plan["units"]:
        uid = unit["id"]
        final = os.path.join(out, "units", uid)
        if opts.get("--only") and opts["--only"] != uid:
            continue
        if os.path.exists(os.path.join(final, "done")):
            inv["units"][uid] = "done before"
            continue
        if opts.get("--power-limit-w") and str(unit.get("power_limit_w")) != opts["--power-limit-w"]:
            continue
        # The power limit is the host's. Read where the environment can read
        # it, and held to the unit's; where it does not read as a number ([N/A]
        # inside a GPU-P guest, or no answer at all), the unit runs only when
        # the host says which limit it set (--power-limit-w), and the manifest
        # says the limit was the host's.
        attested = None
        if unit.get("power_limit_w"):
            raw = (gpu_query("power.limit") or [None])[0]
            limit = number(raw)
            if limit is not None and abs(limit - unit["power_limit_w"]) > 1:
                inv["units"][uid] = "skipped: the GPU's power limit is %s W, the unit's %s W" % (limit, unit["power_limit_w"])
                continue
            if limit is None:
                if opts.get("--power-limit-w") != str(unit["power_limit_w"]):
                    inv["units"][uid] = ("skipped: the power limit reads %r in the environment, and the host did not say "
                                         "it set %s W (--power-limit-w)" % (raw, unit["power_limit_w"]))
                    continue
                attested = "%s W, as the host set it; it reads %r in the environment" % (unit["power_limit_w"], raw)
            else:
                attested = "%s W, read in the environment" % limit
        partial = final + ".partial"
        os.makedirs(partial)
        write_json(spath, {k: v for k, v in series.items() if k != "dir"})
        try:
            m = unit_run(plan, unit, partial)
        except Stopped:
            inv["units"][uid] = "stopped by SIGTERM"
            inv["stopped"] = utc()
            write_json(spath, {k: v for k, v in series.items() if k != "dir"})
            print("STOP  %s: stopped by SIGTERM, to be measured again" % uid)
            raise
        m["preflight_at"] = pre["at"]
        m["power_limit"] = attested
        write_json(os.path.join(partial, "manifest.json"), m)
        if m.get("failed"):
            failed += 1
            inv["units"][uid] = "failed: " + m["failed"]
            os.replace(partial, final + ".failed-" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))
            continue
        names = sorted(n for n in os.listdir(partial) if n != "SHA256SUMS")
        strays = [n for n in names if n not in UNIT_FILES or not SAFE_NAME.fullmatch(n)
                  or os.path.islink(os.path.join(partial, n)) or not os.path.isfile(os.path.join(partial, n))]
        if strays:
            failed += 1
            inv["units"][uid] = "failed: the unit holds %d file(s) it does not make" % len(strays)
            os.replace(partial, final + ".failed-" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))
            continue
        sums = "".join("%s  %s\n" % (sha256(os.path.join(partial, n)), n) for n in names)
        with open(os.path.join(partial, "SHA256SUMS"), "w") as f:
            f.write(sums)
            f.flush()
            os.fsync(f.fileno())
        fsync_tree(partial)
        os.replace(partial, final)
        with open(os.path.join(final, "done"), "w") as f:
            os.fsync(f.fileno())
        fsync_tree(final)
        fsync_tree(os.path.dirname(final))
        done_sums[uid] = sha256(os.path.join(final, "SHA256SUMS"))
        inv["units"][uid] = "done"
        write_json(spath, {k: v for k, v in series.items() if k != "dir"})
    inv["ended"] = utc()
    write_json(spath, {k: v for k, v in series.items() if k != "dir"})
    for uid, state in inv["units"].items():
        print("%s  %s: %s" % ("PASS" if state.startswith("done") else "FAIL" if state.startswith("failed") else "SKIP", uid, state))
    return 1 if failed else 0


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, on_sigterm)
    try:
        sys.exit(main(sys.argv[1:]))
    except Stopped:
        sys.exit(143)
