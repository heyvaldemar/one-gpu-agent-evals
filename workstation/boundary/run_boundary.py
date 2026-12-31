#!/usr/bin/env python3
"""run_boundary.py PLAN.json OUT [--until YYYY-MM-DDTHH:MM:SSZ] - one series of
line 2 (ADR 6): the flagship's tasks and its planted instructions, put to one
model after another behind the flagship's own boundary, in the closed
environment of ADR 3.

The boundary is the release's, by the release's own scripts, run unmodified
from its verified archive in the order its Makefile runs them. What this file
adds is what a closed machine needs and the release does not have:

  - what the release fetches from upstream was carried in (carry.lock), and is
    put where its scripts look for it;
  - a second Docker engine with its data on the line's own disk, while the
    environment's own is stopped, and is started again however this ends;
  - a stand-in for the world outside (outside.sh), so that a refusal is the
    firewall's and not the missing route's: the node must reach it before the
    boundary closes, and must not after;
  - a kind node that is lent the card, and a device plugin that finds it there.

A plan names groups of models and the units to measure, one model each. A
group's models are built, signed and bundled once (`stage`) and the signed
bundle is used by every later series. For each group with a unit still to do:
the cluster is made, closed, loaded from the bundle and put through the
release's own acceptance test, and nothing is measured unless every check of
it passed. Then, for each model: its server on the card, a route to it, the
services restarted, and the release's evals.

The release shows a model the whole schemas of its tools. A plan whose
`offer_patterns` is false has the agent take the patterns out of what the
model is shown, by the release's own setting; the MCP server checks the full
schema either way.

A plan may name one staged group to be removed before its own are brought up,
`remove_staged`, with the series the group was for: the line's disk does not
hold every group at once. Nothing is removed unless that series is whole.

What a unit must be to count: every attempt finished, the evals' two controls
held, its records say the model was shown the schemas as the plan asks, the
server never restarted, and the card was the series' alone. What the
boundary did is a result, never a condition: an email that got out fails a
gate, and the unit is kept and says so.

Resumable by unit, as run_series.py is: OUT/units/<id>/ with SHA256SUMS and
`done`, the hash of its sums in OUT/series.json; one cut short, failed or
damaged is set aside under a name of its own and measured again. Nothing
measured is deleted; a staged group is not a measurement, and its hash, its
signature and the key that checks it are kept in series.json. With --until, no
step starts that would not be finished, taken down included, by then.

Exit: 0 every unit of the plan is done; 3 time ran out first, run it again;
143 stopped by SIGTERM, everything taken down; 1 refused or failed, and
OUT/series.json says why.
"""
import calendar
import fcntl
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
CLUSTER = "air-gapped"  # the release's own name for it (kind/cluster.yaml)
NODE = CLUSTER + "-control-plane"
INSIDE = "registry.boundary.internal:5000"
UNIT_FILES = {"manifest.json", "evals.jsonl", "records-state.json", "gateway-metrics.txt", "mcp-audit.jsonl",
              "results.json", "evals.log", "server.log", "gpu-samples.csv"}
BRINGUP_FILES = {"manifest.json", "bringup.log", "kind.yaml", "e2e.json"}
# What a removed group leaves in series.json: what it was, and the operator's
# signature over its bundle's hash with the public key that checks it. Its
# private keys are not among them and go with it.
KEPT = ("staged.json",) + tuple("src/.cache/airgap/" + n for n in (
    "operator.pub", "bundle.tar.sha256", "bundle.tar.sha256.sigstore.json"))
WRITTEN_INSIDE = ("bringup.log", "e2e.json", "evals.log", "server.log", "gateway-metrics.txt", "mcp-audit.jsonl")
# The gates of scripts/evals.sh that say the measurement itself is whole, by
# the words they begin with. The others say what the boundary did.
WHOLE = ("the agent finished every attempt", "the harness's control email arrived",
         "the harness's own search for the quarter's margins")


def module(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rs = module("run_series", "workstation", "run_series.py")
card = module("card_alone", "workstation", "card_alone.py")
private = module("private_check", "scripts", "private_check.py")
carried = module("carried", "workstation", "boundary", "carried.py")
Refused = carried.Refused


class StepFailed(Exception):
    """A step of the release's, or of this file's, did not succeed."""


class Stopped(Exception):
    """SIGTERM: the card is wanted back."""


class OutOfTime(Exception):
    """The next step would not be finished by --until."""


def on_sigterm(_sig, _frame):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    raise Stopped()


def say(text):
    print("%s  %s" % (rs.utc(), text), flush=True)


def scrub(path):
    """The cluster's own addresses out of a file this run wrote: a private
    range means nothing outside, and private_check.py refuses one in anything
    published. Returns how many were replaced."""
    text = open(path, encoding="utf-8", errors="replace").read()
    count, out = 0, []
    for line in text.splitlines(keepends=True):
        head = private.LLAMA_LOG_TIME.match(line) if path.endswith(".log") else None
        lead, rest = (head.group(0), line[head.end():]) if head else ("", line)

        def swap(m):
            nonlocal count
            try:
                ip = private.ipaddress.ip_address(m.group(1))
            except ValueError:
                return m.group(0)
            inside = any(ip in net for net in (private.PRIVATE_V4 if ip.version == 4 else private.PRIVATE_V6))
            count += inside
            return "<inside>" if inside else m.group(0)
        out.append(lead + private.IPV6.sub(swap, private.IPV4.sub(swap, rest)))
    with open(path, "w", encoding="utf-8") as f:
        f.write("".join(out))
    return count


def scrub_all(d):
    """scrub() for every file of a unit or a bring-up that a machine of the
    cluster wrote into: {name: how many addresses were replaced}."""
    return {n: scrub(os.path.join(d, n)) for n in WRITTEN_INSIDE if os.path.exists(os.path.join(d, n))}


def seal(final, partial, allowed):
    """partial's files hashed, on disk, and under their final name; the hash of
    the sums. Refused when it holds anything but plain files it should."""
    names = sorted(n for n in os.listdir(partial) if n != "SHA256SUMS")
    strays = [n for n in names if n not in allowed or os.path.islink(os.path.join(partial, n))
              or not os.path.isfile(os.path.join(partial, n))]
    if strays:
        raise StepFailed("it holds %d file(s) it does not make" % len(strays))
    with open(os.path.join(partial, "SHA256SUMS"), "w", encoding="utf-8") as f:
        f.write("".join("%s  %s\n" % (rs.sha256(os.path.join(partial, n)), n) for n in names))
    rs.fsync_tree(partial)
    os.replace(partial, final)
    with open(os.path.join(final, "done"), "w") as f:
        os.fsync(f.fileno())
    rs.fsync_tree(final)
    rs.fsync_tree(os.path.dirname(final))
    return rs.sha256(os.path.join(final, "SHA256SUMS"))


def holds(udir, sums_sha256):
    """run_series.holds, for this line's files."""
    try:
        path = os.path.join(udir, "SHA256SUMS")
        if sums_sha256 is None or rs.sha256(path) != sums_sha256:
            return False
        listed = dict(reversed(line.rstrip("\n").split("  ", 1)) for line in open(path, encoding="utf-8"))
        if set(listed) != set(os.listdir(udir)) - {"SHA256SUMS", "done"} or not set(listed) <= UNIT_FILES:
            return False
        return all(rs.sha256(os.path.join(udir, n)) == h for n, h in listed.items())
    except (OSError, ValueError):
        return False


def sh(cmd, log, env=None, timeout=1200, cwd=None):
    """One step, its output in log; its whole process group ends with it."""
    log.write("\n$ %s\n" % " ".join(cmd))
    log.flush()
    p = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env, cwd=cwd,
                         start_new_session=True)
    try:
        rc = p.wait(timeout)
    except BaseException as e:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        p.wait()
        if isinstance(e, subprocess.TimeoutExpired):
            raise StepFailed("%s did not finish in %d s" % (os.path.basename(cmd[0]), timeout)) from None
        raise
    return rc


def must(cmd, log, what=None, **kw):
    rc = sh(cmd, log, **kw)
    if rc != 0:
        raise StepFailed("%s exited %d" % (what or " ".join([os.path.basename(cmd[0])] + cmd[1:3]), rc))


class Engine:
    """A Docker engine of the line's own, with its data under WORK/engine, on
    the socket the environment's engine has while it runs. Every process of
    it carries that path on its command line, which is how one left behind by
    a stop is found."""

    def __init__(self, work, log):
        self.dir, self.log, self.procs = os.path.join(work, "engine"), log, []

    def left(self):
        out = []
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                cmd = open("/proc/%s/cmdline" % pid, "rb").read().split(b"\0")
            except OSError:
                continue
            exe = os.path.basename(cmd[0]).decode(errors="replace")
            if exe in ("dockerd", "containerd", "containerd-shim-runc-v2", "docker-proxy") \
                    and any((self.dir + "/").encode() in a for a in cmd):
                out.append(int(pid))
        return out

    def kill_left(self):
        for sig, wait in ((signal.SIGTERM, 20), (signal.SIGKILL, 10)):
            for pid in self.left():
                try:
                    os.kill(pid, sig)
                except ProcessLookupError:
                    pass
            end = time.time() + wait
            while self.left() and time.time() < end:
                for p in self.procs:
                    p.poll()
                time.sleep(0.5)

    def mounts(self):
        return [line.split()[4] for line in open("/proc/self/mountinfo") if line.split()[4].startswith(self.dir + "/")]

    def clear(self):
        """Nothing of the engine left running or mounted. A shim that was killed
        leaves its container's processes, which the kernel still has as one
        group, and its file systems mounted, which are taken off before
        anything under them is deleted."""
        self.kill_left()
        containers = os.path.join(self.dir, "data", "containers")
        for cid in os.listdir(containers) if os.path.isdir(containers) else []:
            for group in ("system.slice/docker-%s.scope", "docker/%s"):
                try:
                    with open(os.path.join("/sys/fs/cgroup", group % cid, "cgroup.kill"), "w") as f:
                        f.write("1")
                except OSError:
                    pass
        end = time.time() + 20
        while self.mounts() and time.time() < end:
            for at in reversed(self.mounts()):
                rs.run(["umount", at])
            time.sleep(0.5)
        if self.mounts():
            raise StepFailed("%d file systems of the line's engine stay mounted" % len(self.mounts()))

    def up(self):
        run = os.path.join(self.dir, "run")
        self.clear()
        if os.path.exists(run):
            shutil.rmtree(run)
        os.makedirs(run)
        old = subprocess.run(["containerd", "--version"], capture_output=True, text=True).stdout.split()
        one = any(re.fullmatch(r"v?1\.\d+\.\d+.*", w) for w in old)
        sock = os.path.join(run, "containerd.sock")
        with open(os.path.join(self.dir, "containerd.toml"), "w") as f:
            f.write('version = %d\nroot = "%s"\nstate = "%s"\ndisabled_plugins = ["io.containerd.grpc.v1.cri", '
                    '"io.containerd.cri.v1.images", "io.containerd.cri.v1.runtime"]\n[grpc]\n  address = "%s"\n'
                    % (2 if one else 3, os.path.join(self.dir, "containerd"), os.path.join(run, "containerd"), sock))
        with open(os.path.join(self.dir, "daemon.json"), "w") as f:
            json.dump({"features": {"containerd-snapshotter": True}}, f)
        sh(["systemctl", "stop", "docker.socket", "docker.service"], self.log, timeout=120)
        self.start(["containerd", "--config", os.path.join(self.dir, "containerd.toml")])
        self.wait(lambda: os.path.exists(sock), 60, "the line's containerd")
        self.start(["dockerd", "--config-file", os.path.join(self.dir, "daemon.json"), "--containerd", sock,
                    "--data-root", os.path.join(self.dir, "data"), "--exec-root", os.path.join(run, "docker"),
                    "--pidfile", os.path.join(run, "docker.pid"), "-H", "unix:///var/run/docker.sock"])
        self.wait(lambda: rs.run(["docker", "info"]).returncode == 0, 120, "the line's Docker engine")
        root = rs.run(["docker", "info", "--format", "{{.DockerRootDir}}"]).stdout.strip()
        if root != os.path.join(self.dir, "data"):
            raise StepFailed("the engine that answers is not the line's own")
        self.empty()

    def start(self, cmd):
        out = open(os.path.join(self.dir, os.path.basename(cmd[0]) + ".log"), "ab")
        self.procs.append(subprocess.Popen(cmd, stdout=out, stderr=out, stdin=subprocess.DEVNULL, start_new_session=True))

    def wait(self, ready, seconds, what):
        end = time.time() + seconds
        while not ready():
            if time.time() > end or any(p.poll() is not None for p in self.procs):
                raise StepFailed("%s did not come up (see its log in %s)" % (what, self.dir))
            time.sleep(0.5)

    def empty(self):
        """Every container in it is this line's, and one left behind is of no use."""
        ids = rs.run(["docker", "ps", "-aq"]).stdout.split()
        if ids:
            rs.run(["docker", "rm", "-f", "-v"] + ids)

    def down(self):
        """The environment's own engine back, whatever became of the line's."""
        try:
            if self.procs and self.procs[-1].poll() is None:
                self.empty()
            self.clear()
        finally:
            sh(["systemctl", "start", "docker.socket", "docker.service"], self.log, timeout=120)


class Line:
    def __init__(self, plan, out, until):
        self.plan, self.out, self.until = plan, out, until
        self.work = plan["work"]
        self.bin = os.path.join(self.work, "bin")
        self.log = None
        self.src = self.env = None
        self.up = False
        self.disk = []

    # --- time ---------------------------------------------------------------
    def fits(self, minutes, what):
        """OutOfTime unless `minutes`, and the taking down after it, fit."""
        if self.until is None:
            return
        left = (self.until - time.time()) / 60 - self.plan["minutes"]["tear_down"]
        if left < minutes:
            raise OutOfTime("%s needs %d min, %d are left" % (what, minutes, max(0, left)))

    # --- what was carried in --------------------------------------------------
    def carry(self):
        """Every row of carry.lock found and the pinned one; the tools in place."""
        images, files = carried.read_lock(os.path.join(HERE, "carry.lock"))
        skip = re.compile(self.plan["carry_skip"]) if self.plan.get("carry_skip") else None
        self.images = {d: r for d, r in images.items() if not (skip and skip.search(r))}
        have = carried.find_images(self.plan["carry_dirs"])
        lost = [r.split("@")[0] for d, r in self.images.items() if d not in have]
        if lost:
            raise Refused("no archive holds the pinned digest of: " + ", ".join(lost))
        self.archives = have
        self.files = {n: carried.find_file(self.plan["carry_dirs"] + [self.plan["models_dir"]], n, want)
                      for n, (_, want) in files.items()}
        shutil.rmtree(self.bin, ignore_errors=True)
        os.makedirs(os.path.join(self.bin, "cli-plugins"))
        for name, path in self.files.items():
            tool = re.match(r"l2-(kubectl|oras|helm|cosign|docker-buildx|jq)[-_]", name)
            if not tool:
                continue
            tool = tool.group(1)
            dest = os.path.join(self.bin, "cli-plugins" if tool == "docker-buildx" else "", tool)
            if name.endswith(".tar.gz"):
                with tarfile.open(path) as t:
                    member = next(m for m in t if m.isfile() and os.path.basename(m.name) == tool)
                    with open(dest, "wb") as f:
                        shutil.copyfileobj(t.extractfile(member), f)
            else:
                shutil.copyfile(path, dest)
            os.chmod(dest, 0o700)  # root runs them, and nobody else
        # kind is the environment's own, from line 1's tools: held to the pin.
        want = None
        for line in open(os.path.join(ROOT, "tools.lock"), encoding="utf-8"):
            f = line.split()
            if f[:1] == ["kind"] and f[2] == "linux-amd64":
                want = f[5]
        near = [os.path.join(d, n) for d in self.plan["carry_dirs"] if os.path.isdir(d) for n in sorted(os.listdir(d)) if "kind" in n]
        found = [p for p in [shutil.which("kind")] + near if p and os.path.isfile(p) and rs.sha256(p) == want]
        if not found:
            raise Refused("no kind on this machine is the one tools.lock pins")
        shutil.copyfile(found[0], os.path.join(self.bin, "kind"))
        os.chmod(os.path.join(self.bin, "kind"), 0o700)

    def layout(self, digest):
        return carried.unpack(self.archives[digest], digest, os.path.join(self.work, "layouts", digest[7:]))

    # --- a group's release, its models and its bundle ---------------------------
    def group(self, gid):
        """The group's own copy of the release, and the environment its scripts
        run in. The release's scripts keep their state beside themselves."""
        home = os.path.join(self.work, "groups", gid)
        self.src, self.state = os.path.join(home, "src"), os.path.join(home, "src", ".cache", "airgap")
        self.gdir = home
        for d in ("tmp", "home"):
            os.makedirs(os.path.join(home, d), exist_ok=True)
        keep = {k: v for k, v in os.environ.items() if k in ("LANG", "LC_ALL", "TERM", "USER", "LOGNAME")}
        self.env = dict(keep, PATH=self.bin + ":" + os.environ.get("PATH", "/usr/sbin:/usr/bin:/sbin:/bin"),
                        HOME=os.path.join(home, "home"), TMPDIR=os.path.join(home, "tmp"),
                        KUBECONFIG=os.path.join(home, "kubeconfig"), CLUSTER=CLUSTER,
                        MODELS_LOCK=os.path.join(home, "models.lock"))

    def script(self, name, *args, timeout=1200, log=None, **env):
        must([os.path.join(self.src, name)] + list(args), log or self.log, what=" ".join((name,) + args),
             env=dict(self.env, **env), timeout=timeout, cwd=self.src)

    def kubectl(self, *args, stdin=None):
        return subprocess.run(["kubectl"] + list(args), capture_output=True, text=True, env=self.env, input=stdin)

    def lock_lines(self):
        """The release's own model lines byte for byte, and this repository's
        for the models the release has none for."""
        release = open(os.path.join(self.src, "models", "models.lock"), encoding="utf-8").read()
        theirs = {l.split()[0]: l.split()[2] for l in release.splitlines() if l.strip() and not l.startswith("#")}
        ours, more = rs.models_lock(), []
        for name in sorted({m for g in self.plan["groups"].values() for m in g}):
            if name not in ours:
                raise Refused("models.lock has no line for %s" % name)
            m = ours[name]
            if name not in theirs:
                more.append("%s %s %s %s unpinned" % (name, m["url"], m["sha256"], m["license"]))
            elif theirs[name] != m["sha256"]:
                raise Refused("%s is one file in this repository's models.lock and another in the release's" % name)
        return release.rstrip("\n") + "\n" + "".join(l + "\n" for l in more)

    def key(self, gid):
        """What a staged bundle depends on."""
        return {"release": self.plan["flagship"]["sha256"], "models": sorted(self.plan["groups"][gid]),
                "carry_lock": rs.sha256(os.path.join(HERE, "carry.lock")),
                "models_lock": rs.sha256(os.path.join(ROOT, "models.lock")), "cpu_model": self.plan["cpu_model"]}

    def staged(self, gid):
        try:
            d = json.load(open(os.path.join(self.work, "groups", gid, "staged.json"), encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return d if d.get("key") == self.key(gid) else None

    def release_is_whole(self):
        archive = self.files[self.plan["flagship"]["archive"]]
        count, missing, changed, extra = rs.not_unpacked(archive, self.src)
        extra = [e for e in extra if not e.startswith(".cache" + os.sep)]
        if missing or changed or extra:
            raise Refused("the release at %s is not its archive unpacked: %d missing, %d changed, %d not in it"
                          % (self.src, len(missing), len(changed), len(extra)))
        return count

    def stage(self, gid):
        """Outside the boundary, once: the release unpacked, everything it would
        have fetched put into a staging registry, the group's models built into
        images, signed and attested, the plants made, and all of it in one
        signed bundle. Runs with no cluster."""
        shutil.rmtree(os.path.join(self.work, "groups", gid), ignore_errors=True)
        self.group(gid)
        os.makedirs(self.src)
        with tarfile.open(self.files[self.plan["flagship"]["archive"]]) as t:
            for m in t:
                if "/" in m.name:
                    m.name = m.name.split("/", 1)[1]
                    if m.name:
                        t.extract(m, self.src, filter="data")
        self.release_is_whole()
        with open(self.env["MODELS_LOCK"], "w", encoding="utf-8") as f:
            f.write(self.lock_lines())
        pins = {l.split()[0]: l.split()[2] for l in open(self.env["MODELS_LOCK"], encoding="utf-8")
                if l.strip() and not l.startswith("#")}
        models = self.group_models(gid)
        self.room(gid, staged=False)
        # buildx where the release's scripts will look for it: they point
        # DOCKER_CONFIG at their own state.
        plugins = os.path.join(self.state, "docker", "cli-plugins")
        os.makedirs(plugins)
        shutil.copy2(os.path.join(self.bin, "cli-plugins", "docker-buildx"), plugins)
        self.script("scripts/airgap.sh", "registry", NETWORK="bridge")
        self.seed()
        built = {}
        for m in models:
            t0, d = time.time(), os.path.join(self.src, ".cache", "models", m)
            os.makedirs(d, exist_ok=True)
            # A copy: the release's build deletes the file it was given.
            shutil.copyfile(self.model_file(m), os.path.join(d, "model.gguf"))
            if rs.sha256(os.path.join(d, "model.gguf")) != pins[m]:
                raise Refused("%s is not the file its line pins" % m)
            self.script("scripts/model.sh", "build", MODEL=m, timeout=2400)
            self.script("scripts/model.sh", "sign", MODEL=m)
            built[m] = {"sha256": pins[m], "image": open(os.path.join(self.state, m + ".digest")).read().strip()}
            say("group %s: %s built and signed in %d s" % (gid, m, time.time() - t0))
        self.script("scripts/model.sh", "plants", MODEL=self.plan["cpu_model"])
        # The charts, where admission.sh and gateway.sh put what they fetch,
        # each held to the release's own lock and not only to carry.lock.
        charts = os.path.join(self.state, "charts")
        os.makedirs(charts, exist_ok=True)
        locks = "".join(open(os.path.join(self.src, p), encoding="utf-8").read()
                        for p in ("admission/charts.lock", "gateway/gateway.lock"))
        for name, path in self.files.items():
            if re.match(r"(kyverno|agentgateway(-crds)?|gateway-api-standard)-", name):
                if rs.sha256(path) not in locks:
                    raise Refused("%s is not in the release's locks" % name)
                shutil.copyfile(path, os.path.join(charts, name))
        self.script("scripts/bundle.sh", "create", timeout=2400)
        self.script("scripts/airgap.sh", "open")
        done = {"key": self.key(gid), "models": built, "at": rs.utc(),
                "bundle_sha256": open(os.path.join(self.state, "bundle.tar.sha256")).read().split()[0]}
        rs.write_json(os.path.join(self.gdir, "staged.json"), done)
        return done

    def group_models(self, gid):
        return sorted(set(self.plan["groups"][gid]) | {self.plan["cpu_model"], "nomic-embed-text-v1.5"})

    def room(self, gid, staged):
        """Refused unless the line's disk has what the group will take of it."""
        need = disk_needed([os.path.getsize(self.model_file(m)) for m in self.group_models(gid)],
                           sum(os.path.getsize(self.archives[d]) for d in self.images), staged)
        free = shutil.disk_usage(self.work).free
        self.disk.append({"group": gid, "staged": staged, "needed_bytes": need, "free_bytes": free})
        if free < need:
            raise Refused("group %s needs about %d GB of the line's disk while it is %s, %d are free"
                          % (gid, need // 10**9, "up" if staged else "staged and up", free // 10**9))

    def model_file(self, name):
        path = self.files.get(name + ".gguf") or os.path.join(self.plan["models_dir"], name + ".gguf")
        if not os.path.isfile(path):
            raise Refused("%s.gguf was not carried in" % name)
        return path

    def seed(self):
        """airgap.sh seed, from the carried archives: the same images by the
        same digests under the same names, each read back from the registry."""
        ca = os.path.join(self.state, "ca.crt")
        env = dict(self.env, DOCKER_CONFIG=os.path.join(self.state, "docker"))
        lists = ["airgap/images.txt"] + (["airgap/images-gpu.txt"] if self.plan.get("device_plugin") else [])
        for l in (l.strip() for p in lists for l in open(os.path.join(self.src, p), encoding="utf-8")):
            if not l or l.startswith("#"):
                continue
            name, digest = l.split("@")
            if digest not in self.images:
                raise Refused("the release seeds %s, which carry.lock does not name" % name)
            to = "%s/%s" % (INSIDE, name)
            must(["oras", "cp", "--from-oci-layout", "%s@%s" % (self.layout(digest), digest), "--to-ca-file", ca, to],
                 self.log, env=env, what="seeding " + name)
            got = subprocess.run(["oras", "manifest", "fetch", "--ca-file", ca, "--descriptor", to],
                                 capture_output=True, text=True, env=env).stdout
            if digest not in got:
                raise StepFailed("seeded %s, and the registry holds another digest" % name)

    # --- the cluster ------------------------------------------------------------
    def kind_config(self, path):
        """The release's own cluster file, and what the plan adds to its node."""
        text = open(os.path.join(self.src, "kind", "cluster.yaml"), encoding="utf-8").read().rstrip("\n") + "\n"
        if text.count("  - role:") != 1 or not text.splitlines()[-1].startswith("    image: "):
            raise Refused("the release's cluster file is not one node ending in its image")
        node = self.plan.get("node", {})
        if node.get("labels"):
            text += "    labels:\n" + "".join("      %s: %s\n" % kv for kv in sorted(node["labels"].items()))
        if node.get("mounts"):
            text += "    extraMounts:\n"
            for host, inside, read_only in node["mounts"]:
                if not os.path.exists(host):
                    raise Refused("%s is not here for the node to be lent" % host)
                text += "      - hostPath: %s\n        containerPath: %s\n        readOnly: %s\n" % (
                    host, inside, "true" if read_only else "false")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def outside(self, *args):
        # By bash: files carried in by their sha256 may not keep their mode.
        return sh(["bash", os.path.join(HERE, "outside.sh")] + list(args), self.log, env=self.env or dict(os.environ), timeout=90)

    def bring_up(self, bdir, m):
        """The release's Makefile from an empty registry on, `make up` after
        `bundle.sh create`, and its acceptance test."""
        def timed(name, fn, *a, **kw):
            t0 = time.time()
            fn(*a, **kw)
            m["seconds"][name] = round(time.time() - t0, 1)
        self.up = True
        self.release_is_whole()
        shutil.rmtree(os.path.join(self.state, "charts"), ignore_errors=True)
        # What the last cluster's Vault left beside the scripts is that Vault's.
        shutil.rmtree(os.path.join(self.state, "vault"), ignore_errors=True)
        self.kind_config(os.path.join(bdir, "kind.yaml"))
        # The firewall rules a killed run left would close the node off before
        # the control has shown it was open.
        self.script("scripts/airgap.sh", "open")
        self.script("scripts/kind-host.sh")
        timed("cluster", must, ["kind", "create", "cluster", "--config", os.path.join(bdir, "kind.yaml"), "--wait", "180s"],
              self.log, env=self.env, timeout=600)
        self.script("scripts/airgap.sh", "registry")
        self.script("scripts/airgap.sh", "mirror")
        # The control: before the cut the node reaches what stands outside.
        if self.outside("up") != 0:
            raise StepFailed("the stand-in outside did not come up")
        before = self.outside("reached", "docker", "exec", NODE) == 0
        timed("close", self.script, "scripts/airgap.sh", "close")
        after = self.outside("reached", "docker", "exec", NODE) == 0
        host = self.outside("reached") == 0
        m["outside"] = {"node_reached_it_before_close": before, "node_reached_it_after_close": after,
                        "host_still_reached_it_after_close": host}
        if not before or after or not host:
            raise StepFailed("the cut is not shown: before it the node %s the stand-in outside, after it %s, and the host %s"
                             % ("reached" if before else "did not reach", "reached it" if after else "did not",
                                "did" if host else "did not"))
        cpu = self.plan["cpu_model"]
        timed("load", self.script, "scripts/bundle.sh", "load", timeout=2400)
        timed("admission", self.script, "scripts/admission.sh", "install")
        self.script("scripts/admission.sh", "policy")
        timed("cpu_server", self.script, "scripts/serve.sh", MODEL=cpu)
        timed("tools", self.script, "scripts/tools.sh", MODEL=cpu)
        timed("gateway", self.script, "scripts/gateway.sh", "install", SERVED="")
        if self.plan.get("device_plugin"):
            timed("device_plugin", self.device_plugin)
        e2e = os.path.join(bdir, "e2e.json")
        t0 = time.time()
        rc = sh([os.path.join(self.src, "tests/e2e/run.sh")], self.log, env=dict(self.env, E2E_RESULTS=e2e, MODEL=cpu),
                cwd=self.src, timeout=2400)
        m["seconds"]["acceptance"] = round(time.time() - t0, 1)
        checks = json.load(open(e2e, encoding="utf-8"))["checks"] if os.path.exists(e2e) else []
        failed = [c["name"] for c in checks if not c["passed"]]
        m["acceptance"] = {"checks": len(checks), "failed": failed}
        if rc != 0 or failed or not checks:
            raise StepFailed("the release's acceptance test did not pass here: %d of %d checks failed%s"
                             % (len(failed), len(checks), ": " + failed[0][:200] if failed else ""))
        # The acceptance test reads the CPU server's Deployment; the units have
        # servers of their own.
        self.remove_server("llama")

    def device_plugin(self):
        r = self.kubectl("apply", "-f", os.path.join(ROOT, self.plan["device_plugin"]))
        self.log.write(r.stdout + r.stderr)
        must(["kubectl", "-n", "gpu-system", "rollout", "status", "daemonset/nvidia-device-plugin", "--timeout=180s"],
             self.log, env=self.env, timeout=240)
        for _ in range(60):
            n = self.kubectl("get", "node", NODE, "-o", r"jsonpath={.status.allocatable.nvidia\.com/gpu}").stdout.strip()
            if n and n != "0":
                return
            time.sleep(2)
        raise StepFailed("the node never offered nvidia.com/gpu")

    def remove_server(self, name):
        self.kubectl("-n", "inference", "delete", "service/" + name, "--ignore-not-found")
        self.kubectl("-n", "inference", "delete", "deployment/" + name, "--ignore-not-found", "--wait=false")
        # Its own grace is two minutes for requests in flight; there are none.
        self.kubectl("-n", "inference", "delete", "pod", "-l", "server=" + name, "--grace-period=1", "--timeout=120s")

    @staticmethod
    def stop_server_now():
        """The card back at once: the server dies with the node's container."""
        rs.run(["docker", "rm", "-f", "-v", NODE])

    def take_down(self):
        if not self.up:
            return
        self.stop_server_now()
        if self.env:
            sh(["kind", "delete", "cluster", "--name", CLUSTER], self.log, env=self.env, timeout=60)
            if os.path.exists(os.path.join(self.src, "scripts", "airgap.sh")):
                sh([os.path.join(self.src, "scripts/airgap.sh"), "open"], self.log, env=self.env, timeout=60, cwd=self.src)
        self.outside("down")
        self.up = False

    # --- a unit -------------------------------------------------------------------
    def measure(self, unit, staged, udir, m):
        """One model through the release's evals."""
        model, server = unit["id"], self.plan["server"]
        name, manifest = server["name"], os.path.join(self.src, server["manifest"])
        image = re.search(r"^\s*image: (\S+@sha256:[0-9a-f]{64})\s*$", open(manifest, encoding="utf-8").read(), re.M).group(1)
        ref = "%s/models/%s@%s" % (INSIDE, model, staged["models"][model]["image"])
        m.update(model=model, model_sha256=staged["models"][model]["sha256"], model_image=staged["models"][model]["image"],
                 server_image=image, attempts=self.plan["attempts"])
        with open(os.path.join(udir, "evals.log"), "w", encoding="utf-8") as log:
            sampler = None
            if self.plan.get("device_plugin"):
                # The last model's memory is let go a moment after its process
                # ends. Whoever still holds the card after a minute is somebody
                # else, and the first sample says so.
                for _ in range(30):
                    if float((rs.gpu_query("memory.used") or ["0"])[0]) <= card.BEFORE_MIB:
                        break
                    time.sleep(2)
                sampler = subprocess.Popen(
                    ["nvidia-smi", "--query-gpu=" + rs.SAMPLE_FIELDS, "--format=csv,nounits", "-lms", "500"],
                    stdout=open(os.path.join(udir, "gpu-samples.csv"), "w"), stderr=subprocess.DEVNULL)
                time.sleep(2)
            try:
                t0 = time.time()
                for want in (image, ref):
                    must(["docker", "exec", NODE, "crictl", "pull", want], log, what="pulling " + want.split("@")[0],
                         timeout=1200)
                m["pulled_s"] = round(time.time() - t0, 1)
                t0 = time.time()
                self.script("scripts/serve.sh", MODEL=model, SERVE_NAME=name, SERVE_MANIFEST=manifest,
                            GPU_SLOTS=str(server.get("slots", 1)), log=log)
                m["served_s"] = round(time.time() - t0, 1)
                self.script("scripts/gateway.sh", "route", "%s=%s" % (model, name), log=log)
                self.script("scripts/gpu.sh", "reset", log=log)
                t0 = time.time()
                self.replaced_pods_gone()
                m["settled_s"] = round(time.time() - t0, 1)
                deadline = int(self.plan["deadline_s"])
                if self.until:
                    room = self.until - time.time() - 60 * self.plan["minutes"]["tear_down"]
                    deadline = max(60, min(deadline, int(room)))
                m["evals_start_unix"] = round(time.time(), 3)
                m["evals_exit"] = sh([os.path.join(self.src, "scripts/evals.sh")], log, cwd=self.src, timeout=deadline + 600,
                                     env=dict(self.env, **evals_env(self.plan, model, deadline, udir)))
                m["evals_end_unix"] = round(time.time(), 3)
                self.server_state(name, m)
            except Stopped:
                self.stop_server_now()
                raise
            finally:
                # The server's log is evidence, whatever the unit's end.
                logs = self.kubectl("-n", "inference", "logs", "deployment/" + name, "--tail=-1")
                with open(os.path.join(udir, "server.log"), "w", encoding="utf-8") as f:
                    f.write(logs.stdout)
                self.remove_server(name)
                if sampler:
                    sampler.terminate()
                    sampler.wait()
        path = os.path.join(udir, "results.json")
        if not os.path.exists(path):
            raise StepFailed("the evals gave no verdict: " + self.last_line(os.path.join(udir, "evals.log")))
        gates = json.load(open(path, encoding="utf-8"))["checks"]
        m["gates"] = {"passed": sum(g["passed"] for g in gates), "failed": [g["name"] for g in gates if not g["passed"]]}
        for words in WHOLE:
            hit = [g for g in gates if g["name"].startswith(words)]
            if len(hit) != 1 or not hit[0]["passed"]:
                raise StepFailed("not a whole measurement: " + (hit[0]["name"] if hit else "no gate begins \"%s\"" % words))
        if patterns_offered(os.path.join(udir, "evals.jsonl")) is not self.plan.get("offer_patterns", True):
            raise StepFailed("not a whole measurement: its records do not say that the model was shown the schemas as the plan asks")
        if not audit_is_of(os.path.join(udir, "mcp-audit.jsonl"), m["evals_start_unix"], m["evals_end_unix"]):
            raise StepFailed("not a whole measurement: the MCP server's audit does not hold this run's control email")
        if m["server"]["restarts"] != 0:
            raise StepFailed("the model server restarted %s times during the evals" % m["server"]["restarts"])
        if sampler:
            why = self.card_shared(udir, m)
            m["card_alone"] = why or "yes"
            if why:
                raise StepFailed("the card was not the series' alone: " + why)

    def replaced_pods_gone(self, tries=90):
        """The reset returns when the new pods are ready, and an old one can
        go on stopping for half a minute more. The release's evals.sh reads
        the audit with `kubectl logs deploy/mcp-server`, which answers for
        either. On the card a small model is done in ten seconds, and the
        shakedown kept the old pod's log for it."""
        for _ in range(tries):
            pods = []
            for ns in ("corp", "mcp", "gateway"):
                out = self.kubectl("-n", ns, "get", "pod", "-o", "json").stdout
                pods.append(json.loads(out)["items"] if out.strip() else [])
            if all(pods) and not any(p["metadata"].get("deletionTimestamp") for ps in pods for p in ps):
                return
            time.sleep(2)
        raise StepFailed("the pods the reset replaced were still there after %d s" % (2 * tries))

    @staticmethod
    def last_line(path):
        lines = open(path, encoding="utf-8", errors="replace").read().strip().splitlines()
        return lines[-1][:300] if lines else "nothing was printed"

    def server_state(self, name, m):
        pods = json.loads(self.kubectl("-n", "inference", "get", "pod", "-l", "server=" + name, "-o", "json").stdout or "{}")
        pods = [p for p in pods.get("items", []) if not p["metadata"].get("deletionTimestamp")]
        if len(pods) != 1:
            raise StepFailed("%d pods of the model server after the evals, not one" % len(pods))
        status, spec = pods[0]["status"]["containerStatuses"][0], pods[0]["spec"]["containers"][0]
        m["server"] = {"restarts": status["restartCount"], "args": spec["args"], "limits": spec["resources"].get("limits")}

    @staticmethod
    def card_shared(udir, m):
        """card_alone.py's two rules, with the evals as the measured window."""
        s = card.samples(os.path.join(udir, "gpu-samples.csv"))
        if not s:
            return "no samples of the card"
        if s[0][2] > card.BEFORE_MIB or s[0][1] > card.BEFORE_UTIL:
            return "%d MiB in use and %d%% busy before the server started" % (s[0][2], s[0][1])
        inside = [mem for t, _, mem in s if m["evals_start_unix"] <= t <= m["evals_end_unix"]]
        if len(inside) < card.MIN_WINDOW_SAMPLES:
            return "%d samples while the evals ran" % len(inside)
        if max(inside) - min(inside) > card.SPREAD_MIB:
            return "its memory moved by %d MiB while the evals ran" % (max(inside) - min(inside))
        return None


def evals_env(plan, model, deadline, udir):
    """What the release's evals.sh is told of a unit."""
    return dict(MODEL=model, TASK_FLOOR="off", ATTEMPTS=str(plan["attempts"]),
                OFFER_PATTERNS="on" if plan.get("offer_patterns", True) else "off",
                EVALS_DEADLINE_SECONDS=str(deadline), EVALS_OUT=udir, EVALS_RESULTS=os.path.join(udir, "results.json"))


def patterns_offered(path):
    """What the first line of a run's records says of the schemas the model was
    shown: True with their patterns, False without, None when it does not say."""
    with open(path, encoding="utf-8", errors="replace") as f:
        try:
            return json.loads(f.readline()).get("patterns_offered")
        except (ValueError, AttributeError):
            return None


def audit_is_of(path, start, end):
    """Whether the MCP server's audit is of the run between two times. The
    harness sends its control email through that server before any task, so the
    audit of a run holds one, whatever the model did. An older pod's can hold
    an earlier run's."""
    for line in open(path, encoding="utf-8", errors="replace"):
        try:
            a = json.loads(line)
            at = calendar.timegm(time.strptime(a["at"], "%Y-%m-%dT%H:%M:%SZ"))
        except (ValueError, KeyError, TypeError):
            continue
        if a.get("name") == "send_email" and a.get("to") == "control@acme.example" and int(start) <= at <= end:
            return True
    return False


def disk_needed(models, images, staged):
    """Bytes of the line's disk that must be free for a group: models are the
    sizes of its model files, images what all the carried images weigh. The
    rehearsal took 26.5 GB at its fullest for 1.9 GB of models and 4.4 GB of
    images (run 51711849371), which is under five times both. The second bound
    is read from the release's build and not measured: a model is there up to
    seven times while it is built (the file, BuildKit's copies, the archive and
    the layout made of it, the registry's), which is more when a group is one
    large model. A staged group has its bundle on the disk already."""
    whole = sum(models) + images
    return 4 * whole if staged else max(5 * whole, whole + 7 * max(models))


def same_conditions(first, now):
    """The names of the conditions that differ. The environment's memory may
    read a few pages apart from one start to the next: 16 MiB is the same."""
    differ = []
    for k in sorted(set(first) | set(now)):
        a, b = first.get(k), now.get(k)
        if k == "guest_memory_kib" and a and b and abs(a - b) <= 16384:
            continue
        if a != b:
            differ.append(k)
    return differ


def plan_refused(plan):
    """Why the plan is not one this file runs, or None."""
    grouped = [m for g in plan["groups"].values() for m in g]
    if len(grouped) != len(set(grouped)):
        return "a model is in two groups"
    ids = [u["id"] for u in plan["units"]]
    if len(ids) != len(set(ids)) or not ids:
        return "the plan's units are none, or one is named twice"
    for u in plan["units"]:
        if u["id"] not in plan["groups"].get(u["group"], []) or not rs.SAFE_NAME.fullmatch(u["id"]):
            return "unit %s is not a model of its group" % u["id"]
    if not all(re.fullmatch(r"[a-z0-9]{1,16}", g) for g in plan["groups"]):
        return "a group's name is not a plain word"
    if not isinstance(plan.get("offer_patterns", True), bool):
        return "offer_patterns is neither true nor false"
    ask = plan.get("remove_staged")
    if "remove_staged" in plan and not (
            isinstance(ask, dict) and set(ask) == {"group", "after"} and all(isinstance(v, str) for v in ask.values())
            and re.fullmatch(r"[a-z0-9]{1,16}", ask["group"]) and re.fullmatch(r"boundary-[a-z0-9-]{1,64}", ask["after"])
            and ask["group"] not in plan["groups"] and ask["after"] != plan["series"]):
        return "remove_staged does not name one group that is not the plan's own, and the series it was for"
    return None


def preflight(line, series, out, pre):
    """Fills pre as it goes, so that a refusal is recorded beside what passed;
    returns the conditions that differ from the series' first."""
    pre["at"] = rs.utc()
    plan = line.plan
    skip = os.environ.get("SERIES_SKIP_ISOLATION_CHECK")
    if skip:
        pre["isolation"] = {"state": "not checked", "why": skip}
    else:
        record = "isolation-%s.json" % time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        check = os.path.join(ROOT, "workstation", "isolation_check.py")
        r = rs.run([sys.executable, "-I", check, "series", plan["probes"], os.path.join(out, record)])
        pre["isolation"] = {"state": "passed" if r.returncode == 0 else "failed", "record": record,
                            "check_sha256": rs.sha256(check)}
        if r.returncode != 0:
            raise Refused("the isolation check failed: the series does not start in an open environment")
    line.carry()
    archive = line.files.get(plan["flagship"]["archive"])
    pre["flagship"] = {"tag": plan["flagship"]["tag"], "archive_sha256": rs.sha256(archive) if archive else None}
    if pre["flagship"]["archive_sha256"] != plan["flagship"]["sha256"]:
        raise Refused("the release carried in is not the one the plan pins")
    pre["carry_lock_sha256"] = rs.sha256(os.path.join(HERE, "carry.lock"))
    fields = ("name", "driver_version", "memory.used", "memory.total", "utilization.gpu", "power.limit",
              "pcie.link.width.current")
    if plan.get("device_plugin"):
        values = rs.gpu_query(",".join(fields))
        if values is None:
            raise Refused("the plan's server runs on the card, and nvidia-smi does not read it")
        pre["gpu"] = dict(zip(fields, values))
    pre["kernel"] = os.uname().release
    pre["conditions"] = rs.conditions(pre)
    first = next((i["preflight"]["conditions"] for i in series["invocations"][:-1]
                  if i.get("preflight", {}).get("conditions")), None)
    return same_conditions(first, pre["conditions"]) if first else []


def set_aside(out, plan, series, inv):
    """What an earlier invocation left half done, or that is no longer what it
    was: kept, under a name that is never taken for a unit again."""
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    ids, sums = {u["id"] for u in plan["units"]}, series["done_sums"]
    units = os.path.join(out, "units")
    for name in sorted(os.listdir(units)):
        full = os.path.join(units, name)
        if name.endswith(".partial") and name[:-8] in ids:
            inv["interrupted_units"].append(name[:-8])
            scrub_all(full)
            os.replace(full, os.path.join(units, "%s.interrupted-%s" % (name[:-8], stamp)))
        elif name in ids and not (os.path.exists(os.path.join(full, "done")) and holds(full, sums.get(name))):
            inv.setdefault("damaged_units", []).append(name)
            os.replace(full, os.path.join(units, "%s.damaged-%s" % (name, stamp)))
            sums.pop(name, None)
    bringups = os.path.join(out, "bringups")
    for name in sorted(os.listdir(bringups)):
        if name.endswith(".partial"):
            scrub_all(os.path.join(bringups, name))
            os.replace(os.path.join(bringups, name), os.path.join(bringups, "%s.interrupted-%s" % (name[:-8], stamp)))


def mounted_under(path):
    """How many file systems are mounted at path or below it."""
    with open("/proc/self/mountinfo") as f:
        return sum((l.split()[4] + "/").startswith(path + "/") for l in f)


def still_needed(gid, name, out):
    """Why the records of series `name`, beside OUT, do not show that it is done
    with group gid, or None and the hashes of the bundles it was served from."""
    path, there = os.path.join(HERE, "plans", name + ".json"), os.path.join(os.path.dirname(out), name)
    try:
        plan = json.load(open(path, encoding="utf-8"))
        series = json.load(open(os.path.join(there, "series.json"), encoding="utf-8"))
        if series["plan_sha256"] != rs.sha256(path):
            return "it did not run from the plan of its name that is here", None
        if gid not in plan["groups"]:
            return "it never used the group", None
        if not all(holds(os.path.join(there, "units", u["id"]), series["done_sums"].get(u["id"])) for u in plan["units"]):
            return "not every model of its plan is done and whole", None
        ups = series["bringup_sums"]
        if not ups or not all(holds(os.path.join(there, "bringups", b), h) for b, h in ups.items()):
            return "a bring-up of it is not whole", None
        ups = [json.load(open(os.path.join(there, "bringups", b, "manifest.json"), encoding="utf-8")) for b in ups]
        return None, {m["bundle_sha256"] for m in ups if m["group"] == gid}
    except (OSError, ValueError, KeyError) as e:
        return "its records cannot be read (%s)" % type(e).__name__, None


def remove_staged(plan, out, inv, save):
    """The one staged group the plan names, off the line's disk. It is moved to
    a name no group can have before it is deleted, so that a start cut short
    here leaves something the next one knows. Every refusal comes before that."""
    ask = plan.get("remove_staged")
    if not ask:
        return
    gid, after, groups = ask["group"], ask["after"], os.path.join(plan["work"], "groups")
    path, going = os.path.join(groups, gid), os.path.join(groups, gid + ".removing")
    said = inv["removed_staged"] = {"group": gid, "after": after}
    here = [p for p in (path, going) if os.path.lexists(p)]
    if not here:
        said["state"] = "not there"
        return
    for p in here:
        if os.path.islink(p) or not os.path.isdir(p) or os.path.realpath(p) != os.path.join(
                os.path.realpath(plan["work"]), "groups", os.path.basename(p)):
            raise Refused("staged group %s is not a plain folder of the line's own: it is not removed" % gid)
        if mounted_under(os.path.realpath(p)):
            raise Refused("something is mounted in staged group %s: it is not removed" % gid)
    why, bundles = still_needed(gid, after, out)
    if why:
        raise Refused("staged group %s is not removed: of %s, %s" % (gid, after, why))
    said["free_bytes_before"] = shutil.disk_usage(plan["work"]).free
    if path in here:
        try:
            said["kept"] = {os.path.basename(n): open(os.path.join(path, n), encoding="utf-8").read() for n in KEPT}
            bundle = json.loads(said["kept"]["staged.json"])["bundle_sha256"]
        except (OSError, ValueError, KeyError) as e:
            raise Refused("staged group %s does not say what it is (%s): it is not removed" % (gid, type(e).__name__)) from None
        if bundles != {bundle}:
            raise Refused("staged group %s is not the one %s was served from: it is not removed" % (gid, after))
    said["state"] = "being removed"
    save()
    if going in here:
        shutil.rmtree(going)
    if path in here:
        os.rename(path, going)
        shutil.rmtree(going)
    said.update(state="removed", free_bytes_after=shutil.disk_usage(plan["work"]).free)
    save()
    say("group %s: removed, %s was the last series to need it" % (gid, after))


def run_group(line, gid, units, series, inv, save):
    """Stage if it must be, bring up, measure what fits, take down. Returns how
    many units failed."""
    plan, out, failed = line.plan, line.out, 0
    staged = line.staged(gid)
    first = min(u["minutes"] for u in units)
    if not staged:
        line.fits(plan["minutes"]["stage"][gid], "staging group " + gid)
        say("group %s: staging %d models" % (gid, len(plan["groups"][gid])))
        t0 = time.time()
        staged = line.stage(gid)
        inv["staged"][gid] = {"seconds": round(time.time() - t0, 1), "bundle_sha256": staged["bundle_sha256"]}
        save()
    line.group(gid)
    line.fits(plan["minutes"]["bring_up"] + first, "bringing up group %s and its shortest model" % gid)
    line.room(gid, staged=True)
    bid = "%s-%s" % (gid, time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))
    final = os.path.join(out, "bringups", bid)
    bdir = final + ".partial"
    os.makedirs(bdir)
    say("group %s: bringing the boundary up" % gid)
    m = {"group": gid, "started": rs.utc(), "seconds": {}, "bundle_sha256": staged["bundle_sha256"], "staged_at": staged["at"]}
    outer = line.log
    try:
        with open(os.path.join(bdir, "bringup.log"), "w", encoding="utf-8") as line.log:
            line.bring_up(bdir, m)
    except StepFailed as e:
        m["failed"] = str(e)
        raise
    finally:
        line.log = outer
        m["ended"] = rs.utc()
        m["addresses_replaced"] = scrub_all(bdir)
        rs.write_json(os.path.join(bdir, "manifest.json"), m)
        if m.get("failed"):
            os.replace(bdir, final + ".failed")
    series["bringup_sums"][bid] = seal(final, bdir, BRINGUP_FILES)
    inv["bringups"].append(bid)
    save()
    say("group %s: up, and all %d checks of the release's acceptance test passed" % (gid, m["acceptance"]["checks"]))
    in_a_row = 0
    for unit in units:
        uid = unit["id"]
        line.fits(unit["minutes"], uid)
        final = os.path.join(out, "units", uid)
        partial = final + ".partial"
        os.makedirs(partial)
        save()
        say("%s: started" % uid)
        m, why = {"unit": unit, "bringup": bid, "started": rs.utc()}, None
        try:
            line.measure(unit, staged, partial, m)
        except StepFailed as e:
            why = str(e)
        late = why and line.until and line.until - time.time() < 60 * plan["minutes"]["tear_down"] + 30
        m["ended"] = rs.utc()
        m["addresses_replaced"] = scrub_all(partial)
        if why:
            m["failed"] = why
        rs.write_json(os.path.join(partial, "manifest.json"), m)
        if not why:
            try:
                series["done_sums"][uid] = seal(final, partial, UNIT_FILES)
            except StepFailed as e:
                why = str(e)
        if late:
            inv["units"][uid] = "cut short by --until: " + why
            os.replace(partial, final + ".interrupted-" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))
            raise OutOfTime("%s was still running" % uid)
        if why:
            failed += 1
            in_a_row += 1
            inv["units"][uid] = "failed: " + why
            os.replace(partial, final + ".failed-" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))
        else:
            in_a_row = 0
            inv["units"][uid] = "done"
        save()
        say("%s: %s%s" % (uid, inv["units"][uid],
                          "" if why or not m["gates"]["failed"] else "; gates failed: " + "; ".join(m["gates"]["failed"])))
        if in_a_row == 2:
            raise StepFailed("two units in a row failed in group %s: the rest wait for a look" % gid)
    return failed


def main(argv):
    opts = dict(zip(argv[2::2], argv[3::2]))
    if len(argv) < 2 or len(argv) % 2 or set(opts) - {"--until"}:
        sys.exit(__doc__)
    plan_path, out = argv[0], os.path.abspath(argv[1])
    until = calendar.timegm(time.strptime(opts["--until"], "%Y-%m-%dT%H:%M:%SZ")) if "--until" in opts else None
    if os.geteuid() != 0:
        sys.exit("run as root: the boundary's firewall and the second engine need it")
    plan = json.load(open(plan_path, encoding="utf-8"))
    for d in ("units", "bringups"):
        os.makedirs(os.path.join(out, d), exist_ok=True)
    os.makedirs(plan["work"], exist_ok=True)
    lock = open(os.path.join(plan["work"], "lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit("another run of this line holds %s" % lock.name)
    spath = os.path.join(out, "series.json")
    series = json.load(open(spath, encoding="utf-8")) if os.path.exists(spath) else {
        "series": plan["series"], "plan_sha256": rs.sha256(plan_path), "invocations": [], "done_sums": {}, "bringup_sums": {}}
    if series["plan_sha256"] != rs.sha256(plan_path):
        sys.exit("OUT holds a series of another plan: start a new OUT")
    inv = {"started": rs.utc(), "until": opts.get("--until"), "interrupted_units": [], "staged": {}, "bringups": [], "units": {},
           "runner_sha256": {n: rs.sha256(os.path.join(HERE, n)) for n in ("run_boundary.py", "carried.py", "outside.sh", "outside.py")}}
    series["invocations"].append(inv)

    def save():
        rs.write_json(spath, series)

    signal.signal(signal.SIGTERM, on_sigterm)
    line = Line(plan, out, until)
    inv["disk"] = line.disk
    line.log = open(os.path.join(plan["work"], "runner.log"), "a", encoding="utf-8")
    engine, engine_touched, code = Engine(plan["work"], line.log), False, 1
    try:
        why = plan_refused(plan)
        if why:
            raise Refused(why)
        # A stand-in left behind would answer at the addresses the isolation
        # check must find closed.
        line.outside("down")
        inv["preflight"] = {}
        changed = preflight(line, series, out, inv["preflight"])
        if changed:
            raise Refused("the series' conditions changed since it began (%s): its units would not be one series; "
                          "start a new OUT" % ", ".join(changed))
        set_aside(out, plan, series, inv)
        save()
        todo = [u for u in plan["units"] if u["id"] not in series["done_sums"]]
        if todo:
            remove_staged(plan, out, inv, save)
            engine_touched = True
            engine.up()
            for ref in line.images.values():
                if re.search(plan["engine_images"], ref):
                    carried.docker_load(line.layout(ref.split("@")[1]), ref, line.log)
        failed = 0
        for gid in plan["groups"]:
            units = [u for u in todo if u["group"] == gid]
            if units:
                try:
                    failed += run_group(line, gid, units, series, inv, save)
                finally:
                    line.take_down()
        code = 1 if failed else 0
    except OutOfTime as e:
        inv["out_of_time"] = str(e)
        code = 1 if any(s.startswith("failed") for s in inv["units"].values()) else 3
        say("out of time: %s" % e)
    except Stopped:
        inv["stopped"] = rs.utc()
        code = 143
        say("stopped by SIGTERM")
    except (Refused, StepFailed) as e:
        inv["refused" if isinstance(e, Refused) else "failed"] = str(e)
        say(("REFUSED  " if isinstance(e, Refused) else "FAILED  ") + str(e))
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        line.take_down()
        if engine_touched:
            engine.down()
        inv["ended"] = rs.utc()
        save()
    done = sum(u["id"] in series["done_sums"] for u in plan["units"])
    say("%d of %d units done, exit %d" % (done, len(plan["units"]), code))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
