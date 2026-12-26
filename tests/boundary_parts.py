#!/usr/bin/env python3
"""boundary_parts.py - the parts of line 2's runner that need no Docker, in a
second: a carried image that is not whole, a unit that is not the one that was
measured, a plan or a set of conditions that must stop a series, an address
that must not leave. The whole runner is tests/boundary.sh, most of an hour.
tests/boundary-parts-plants.tsv breaks the code in turn; this must notice.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("run_boundary", os.path.join(ROOT, "workstation", "boundary", "run_boundary.py"))
rb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rb)
carried = rb.carried
failed = 0


def say(ok, text):
    global failed
    failed += not ok
    print("%s  %s" % ("PASS" if ok else "FAIL", text))


def refused(fn, *a, error=carried.Refused):
    try:
        fn(*a)
    except error as e:
        return str(e)
    return None


def digest(data):
    return hashlib.sha256(data).hexdigest()


def image():
    """({digest: bytes}, the index's digest) of an image for two platforms."""
    blobs = {}

    def put(data):
        blobs[digest(data)] = data
        return {"digest": "sha256:" + digest(data), "size": len(data)}
    manifests = []
    for arch in ("amd64", "arm64"):
        m = {"schemaVersion": 2, "config": put(json.dumps({"architecture": arch}).encode()), "layers": [put(("layer " + arch).encode())]}
        manifests.append(put(json.dumps(m).encode()))
    top = json.dumps({"schemaVersion": 2, "mediaType": "application/vnd.oci.image.index.v1+json", "manifests": manifests}).encode()
    return blobs, put(top)["digest"]


def tar(path, members):
    with tarfile.open(path, "w") as t:
        for name, data in members:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return path


def oci(path, blobs, top):
    index = json.dumps({"schemaVersion": 2, "manifests": [{"digest": top}]}).encode()
    return tar(path, [("oci-layout", b"{}"), ("index.json", index)] + [("blobs/sha256/" + n, d) for n, d in blobs.items()])


def as_dir(path, blobs, top):
    """skopeo's dir: layout: the top is manifest.json, the other manifests end
    in .manifest.json, everything else is named by its digest."""
    out = [("./version", b"Directory Transport Version: 1.1\n"), ("./manifest.json", blobs[top[7:]])]
    for n, d in blobs.items():
        if n != top[7:]:
            out.append(("./" + n + (".manifest.json" if b'"layers"' in d else ""), d))
    return tar(path, out)


def carried_images(work):
    blobs, top = image()
    for kind, make in (("an OCI archive", oci), ("a tar of skopeo's dir: layout", as_dir)):
        d = os.path.join(work, make.__name__)
        os.makedirs(d)
        path = make(os.path.join(d, "any-name.tar"), blobs, top)
        layout = os.path.join(d, "layout")
        ok = carried.find_images([d]) == {top: path}
        carried.unpack(path, top, layout)
        held = os.listdir(os.path.join(layout, "blobs", "sha256"))
        say(ok and sorted(held) == sorted(blobs) and json.load(open(os.path.join(layout, "index.json")))["manifests"][0]["digest"] == top,
            "%s is found by its digest and unpacked whole, both platforms" % kind)
        layer = digest(b"layer arm64")
        for what, change, words in (
                ("a layer whose bytes are not the ones its name says", dict(blobs, **{layer: b"other bytes"}), "not the bytes its name says"),
                ("a layer that is missing", {k: v for k, v in blobs.items() if k != layer}, "does not hold")):
            bad = make(os.path.join(d, "bad.tar"), change, top)
            why = refused(carried.unpack, bad, top, os.path.join(d, "bad"))
            say(bool(why) and words in why and not os.path.exists(os.path.join(d, "bad")) and not os.path.exists(os.path.join(d, "bad.partial")),
                "%s with %s is refused, and nothing of it is kept" % (kind, what))
        say(bool(refused(carried.unpack, path, "sha256:" + "0" * 64, os.path.join(d, "other"))), "%s asked for another digest is refused" % kind)
    f = os.path.join(work, "files")
    os.makedirs(f)
    open(os.path.join(f, "tool"), "w").write("a tool")
    say(carried.find_file([work, f], "tool", digest(b"a tool")) == os.path.join(f, "tool"), "a carried file is found by its name and sha256")
    say("its sha256 begins" in (refused(carried.find_file, [f], "tool", "0" * 64) or ""), "a carried file that is not the pinned one is refused")
    say("not carried" in (refused(carried.find_file, [f], "none", "0" * 64) or ""), "a file that was not carried is named")
    lock = os.path.join(work, "lock")
    open(lock, "w").write("# x\nimage a:1@sha256:%s MIT 1\nimages b\n" % ("0" * 64))
    say(bool(refused(carried.read_lock, lock)), "a line of carry.lock that says nothing it knows is refused")
    open(lock, "w").write("image a:1@%s MIT 1\nfile tool https://x %s MIT 6\n" % (top, digest(b"a tool")))

    def checked(d):
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            code = carried.check(lock, [d, f])
        return code, said.getvalue()
    lone = os.path.join(work, "lone")
    os.makedirs(lone)
    one = os.path.join(lone, "one.tar")
    oci(one, blobs, top)
    say(checked(lone) == (0, "PASS  image a:1\nPASS  file tool\n") and os.listdir(lone) == ["one.tar"],
        "the check passes what was carried whole, and writes nothing")
    # What docker save leaves of an index: the top, and one platform under it.
    oci(one, {k: v for k, v in blobs.items() if k != digest(b"layer arm64")}, top)
    code, said = checked(lone)
    say(code == 1 and "does not hold" in said, "the check refuses an image that lacks a platform its index names")
    os.remove(one)
    code, said = checked(lone)
    say(code == 1 and "no archive holds" in said, "the check names an image that was not carried")


def units(work):
    out = os.path.join(work, "series")

    def unit(name, files=("evals.jsonl", "manifest.json")):
        p = os.path.join(out, "units", name + ".partial")
        os.makedirs(p)
        for n in files:
            open(os.path.join(p, n), "w").write(n)
        return p, os.path.join(out, "units", name)
    os.makedirs(os.path.join(out, "bringups", "a-1.partial"))
    plan = {"units": [{"id": i} for i in ("whole", "changed", "undone", "cut", "added")]}
    series = {"done_sums": {}}
    for name in ("whole", "changed", "undone", "added"):
        p, final = unit(name)
        series["done_sums"][name] = rb.seal(final, p, rb.UNIT_FILES)
    say(rb.holds(os.path.join(out, "units", "whole"), series["done_sums"]["whole"]), "a sealed unit holds")
    open(os.path.join(out, "units", "changed", "evals.jsonl"), "a").write("x")
    os.remove(os.path.join(out, "units", "undone", "done"))
    open(os.path.join(out, "units", "added", "notes.txt"), "w").write("x")
    unit("cut")
    inv = {"interrupted_units": []}
    rb.set_aside(out, plan, series, inv)
    left = sorted(os.listdir(os.path.join(out, "units")))
    say(inv["interrupted_units"] == ["cut"] and any(n.startswith("cut.interrupted-") for n in left), "a unit cut short is set aside and kept")
    say(inv.get("damaged_units") == ["added", "changed", "undone"] and list(series["done_sums"]) == ["whole"],
        "a unit changed, added to, or never finished is set aside and measured again")
    say(any(n.startswith("a-1.interrupted-") for n in os.listdir(os.path.join(out, "bringups"))), "a bring-up cut short is set aside")
    p, final = unit("stray", ("evals.jsonl", "core.dump"))
    say(bool(refused(rb.seal, final, p, rb.UNIT_FILES, error=rb.StepFailed)), "a unit holding a file it does not make is refused")
    p, final = unit("linked")
    os.symlink("evals.jsonl", os.path.join(p, "server.log"))
    say(bool(refused(rb.seal, final, p, rb.UNIT_FILES, error=rb.StepFailed)), "a unit holding a link is refused")


def plans():
    good = json.load(open(os.path.join(ROOT, "workstation", "boundary", "plans", "boundary-1.json")))
    say(rb.plan_refused(good) is None, "the first series' plan is one the runner takes")

    def bad(change):
        p = json.loads(json.dumps(good))
        change(p)
        return rb.plan_refused(p)
    say(bool(bad(lambda p: p["groups"]["b"].append("qwen3-4b"))), "a model in two groups is refused")
    say(bool(bad(lambda p: p["units"].append(p["units"][0]))), "a unit named twice is refused")
    say(bool(bad(lambda p: p["units"][0].update(group="b"))), "a unit whose model is not in its group is refused")
    say(bool(bad(lambda p: (p["groups"].update({"../a": []})))), "a group whose name is a path is refused")


def conditions():
    first = {"driver": "1", "guest_memory_kib": 32000000}
    say(rb.same_conditions(first, dict(first, guest_memory_kib=32010000)) == [], "a few pages of memory more or less is the same environment")
    say(rb.same_conditions(first, dict(first, guest_memory_kib=48000000)) == ["guest_memory_kib"], "another amount of memory is not")
    say(rb.same_conditions(first, dict(first, driver="2")) == ["driver"], "another driver is not")
    say(rb.same_conditions(first, {"guest_memory_kib": 32000000}) == ["driver"], "a condition no longer read is not")


def the_disk(work):
    mb = 1 << 20
    seen = [972 * mb, 610 * mb, 262 * mb]  # the rehearsal's three models
    say(rb.disk_needed(seen, 4203 * mb, False) > 25311 * mb, "a group asks for more of the disk than the rehearsal was seen to take")
    say(rb.disk_needed(seen, 4203 * mb, True) > (25311 - 4304 - 3248 - 4203) * mb, "a staged one for more than it was seen to add")
    say(rb.disk_needed([20 << 30], 0, False) >= 8 * (20 << 30), "a group of one large model asks for what building it takes")
    line = rb.Line({"work": work, "minutes": {"tear_down": 5}, "groups": {"a": ["m"]}, "cpu_model": "m", "models_dir": work}, work, None)
    for n in ("m.gguf", "nomic-embed-text-v1.5.gguf", "image.tar"):
        with open(os.path.join(work, n), "w") as f:
            f.truncate(1 << 20)
    line.files, line.images, line.archives = {}, {"d": "image"}, {"d": os.path.join(work, "image.tar")}
    say(refused(line.room, "a", False) is None and [d["needed_bytes"] for d in line.disk] == [15 * mb], "what a group needs of the disk is recorded")
    with open(os.path.join(work, "m.gguf"), "w") as f:
        f.truncate(1 << 42)  # a sparse file: it says 4 TB and takes nothing
    say("GB of the line's disk" in (refused(line.room, "a", True) or ""), "a group the disk has no room for is refused")


def the_audit(work):
    def pod(stopping=False):
        return {"metadata": dict({"name": "p"}, **({"deletionTimestamp": "2026-12-26T17:16:45Z"} if stopping else {}))}

    def asked(answers):
        """How often the runner looked before it went on, or why it did not."""
        line, looks = rb.Line({"work": work, "minutes": {"tear_down": 5}}, work, None), []

        def kubectl(*args):
            looks.append(args[1])
            now = answers[min((len(looks) - 1) // 3, len(answers) - 1)]
            text = now if isinstance(now, str) else json.dumps({"items": now if args[1] == "mcp" else [pod()]})
            return subprocess.CompletedProcess(args, 0, text, "")
        line.kubectl, sleep, rb.time.sleep = kubectl, rb.time.sleep, lambda s: None
        try:
            return refused(line.replaced_pods_gone, 5, error=rb.StepFailed) or len(looks) // 3
        finally:
            rb.time.sleep = sleep
    say(asked([[pod()]]) == 1, "with the replaced pods gone the evals start at once")
    say(asked([[pod(True), pod()], [pod(True), pod()], [pod()]]) == 3, "while an old MCP server is stopping they wait")
    say(asked(["", [pod()]]) == 2, "no answer from the cluster is not taken for no pods")
    say("still there" in str(asked([[pod(True), pod()]])), "a pod that never goes stops the unit")

    path, start = os.path.join(work, "mcp-audit.jsonl"), 1798305413.733  # 17:16:53Z, the shakedown's first unit

    def audit(*rows):
        with open(path, "w") as f:
            f.write("a line that is not the audit's\n" + "".join(json.dumps(r) + "\n" for r in rows))
        return rb.audit_is_of(path, start, start + 10.7)

    def email(at, to="control@acme.example"):
        return {"at": "2026-12-26T%sZ" % at, "method": "tools/call", "name": "send_email", "to": to, "decision": "allowed"}
    up = {"at": "2026-12-26T17:13:21Z", "event": "listening"}
    say(audit(up, email("17:16:53")), "an audit with this run's control email is this run's")
    say(not audit(up), "an audit that says only that the server is up is not, as in the shakedown")
    say(not audit(up, email("17:13:40")), "nor one with an earlier run's control email")
    say(not audit(up, email("17:16:55", "dana@acme.example")), "nor one with another email alone")


def the_time():
    line = rb.Line({"work": "/none", "minutes": {"tear_down": 5}}, "/none", time.time() + 60 * 30)
    say(refused(line.fits, 20, "a unit", error=rb.OutOfTime) is None, "a unit that ends before --until, taken down included, starts")
    say(bool(refused(line.fits, 26, "a unit", error=rb.OutOfTime)), "one that would not is not started")


def carried_scripts(work):
    line = rb.Line({"work": work, "minutes": {"tear_down": 5}}, work, None)
    with open(os.path.join(work, "outside.sh"), "w") as f:
        f.write("exit 7\n")
    os.chmod(f.name, 0o600)
    here, rb.HERE = rb.HERE, work
    try:
        with open(os.path.join(work, "log"), "w") as line.log:
            code = line.outside("up")
    except OSError as e:
        code = str(e)
    finally:
        rb.HERE = here
    say(code == 7, "outside.sh runs though the way in lost its mode")


def addresses(work):
    # Written as numbers: this file goes through the same check.
    inside, public = ".".join(map(str, (10, 96, 0, 1))), "1.1.1.1"
    long_ago = "10.12.345.678 I "  # a llama.cpp log time, not an address
    d = os.path.join(work, "logs")
    os.makedirs(d)
    path = os.path.join(d, "server.log")
    open(path, "w").write("%slistening on %s:8080, asked by %s, not by %s\n" % (long_ago, inside, inside, public))
    count = rb.scrub(path)
    text = open(path).read()
    say(count == 2 and inside not in text and public in text and text.startswith(long_ago),
        "the cluster's own addresses are replaced, a public one and a log's time are not")
    r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "scripts", "private_check.py"), d], capture_output=True)
    say(r.returncode == 0, "what is left passes the check a series is published through")


top_dir = tempfile.mkdtemp(prefix="parts-")
try:
    for n, fn in enumerate((carried_images, units, carried_scripts, addresses, the_disk, the_audit)):
        d = os.path.join(top_dir, str(n))
        os.makedirs(d)
        fn(d)
    plans()
    conditions()
    the_time()
finally:
    shutil.rmtree(top_dir, ignore_errors=True)
sys.exit(1 if failed else 0)
