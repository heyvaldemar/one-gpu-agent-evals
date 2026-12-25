#!/usr/bin/env python3
"""line2_static.py carry|line2 BOUNDARY - line 2 held to the release it runs.

BOUNDARY is the unpacked release sources.lock names `boundary`. Called by
scripts/validate.sh, which prints nothing of its own for these two:
  carry  carry.lock names every image, tool, chart and file the release would
         fetch, by the release's own pins, and no other, but for the two
         tools it expects of its host
  line2  the plans are three series of one plan and a shakedown on the same
         groups; what they serve and with what is the release's; the
         published table has a line for each model
"""
import importlib.util
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOST_TOOLS = ("l2-docker-buildx-", "l2-jq-")
check, REL = sys.argv[1:]
bad = []


def text(*path):
    return open(os.path.join(*path), encoding="utf-8").read()


def rows(*path):
    return [l.split() for l in text(*path).splitlines() if l.strip() and not l.lstrip().startswith("#")]


def boundary_pin():
    f = next((r for r in rows(ROOT, "sources.lock") if r[0] == "boundary"), None)
    if not f:
        sys.exit("FAIL  %s: sources.lock names no release `boundary`" % check)
    return f


def carry():
    lock = rows(ROOT, "workstation", "boundary", "carry.lock")
    images = {r[1] for r in lock if r[0] == "image"}
    files = {r[1]: (r[2], r[3]) for r in lock if r[0] == "file"}
    if len(images) + len(files) != len(lock):
        bad.append("a line of carry.lock is neither an image nor a file, or is there twice")
    ref = r"[\w./-]+:[\w.-]+@sha256:[0-9a-f]{64}"
    want = {r[0] for n in ("images.txt", "images-gpu.txt", "registry.ref") for r in rows(REL, "airgap", n)}
    want |= set(re.findall(r"^\s*image: (%s)" % ref, text(REL, "kind", "cluster.yaml"), re.M))
    want |= set(re.findall(r"^BUILDKIT=(%s)" % ref, text(REL, "scripts", "model.sh"), re.M))
    want |= {r for r in re.findall(ref, text(REL, "ci-images.pins")) if r.startswith("httpd:")}
    bad.extend("the release runs %s, which carry.lock does not name" % i for i in sorted(want - images))
    bad.extend("carry.lock names %s, which the release does not run" % i for i in sorted(images - want))
    # sha256 -> what it is, everything the release's own locks pin for this machine
    pinned = {r[5]: "%s %s" % (r[0], r[1]) for r in rows(REL, "tools.lock") if r[2] == "linux-amd64" and r[0] in ("kubectl", "oras", "helm", "cosign")}
    pinned.update({r[3]: "the chart %s" % r[0] for r in rows(REL, "admission", "charts.lock")})
    pinned.update({r[3]: "%s %s" % (r[1], r[2]) for r in rows(REL, "gateway", "gateway.lock") if r[0] in ("crds", "chart")})
    pinned.update({r[2]: r[0] for r in rows(REL, "models", "models.lock") if r[0].startswith("nomic-")})
    pinned[boundary_pin()[3]] = "the release's own archive"
    have = {sha: n for n, (_, sha) in files.items() if not n.startswith(HOST_TOOLS)}
    bad.extend("the release pins %s, and carry.lock has no file of that sha256" % pinned[s] for s in sorted(set(pinned) - set(have)))
    bad.extend("%s in carry.lock is not a file the release pins" % have[s] for s in sorted(set(have) - set(pinned)))
    if sorted(n[:len(p)] for n in files for p in HOST_TOOLS if n.startswith(p)) != sorted(HOST_TOOLS):
        bad.append("carry.lock does not name one docker-buildx and one jq")
    return "%d images and %d files, the release's own pins and none missing" % (len(images), len(files))


def module(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def line2():
    sys.dont_write_bytecode = True
    runner = module("run_boundary", "workstation", "boundary", "run_boundary.py")
    os.environ["BOUNDARY"] = REL
    recompute = module("line2", "scripts", "line2.py")
    plans = {n: json.loads(text(ROOT, "workstation", "boundary", "plans", n + ".json"))
             for n in ("boundary-1", "boundary-2", "boundary-3", "boundary-shakedown-1")}
    _, _, tag, sha = boundary_pin()
    names = {r[0] for r in rows(ROOT, "models.lock")}
    gpu = text(REL, "manifests", "inference", "llama-gpu.yaml")
    label = re.search(r"nodeSelector:\n\s+(\S+): (\S+)", gpu).groups()
    plugin = text(ROOT, "workstation", "boundary", "device-plugin.yaml")

    def same(p):
        return {k: v for k, v in p.items() if k not in ("series", "_about", "units", "attempts")}
    first = plans["boundary-1"]
    for n, p in plans.items():
        why = runner.plan_refused(p)
        if why:
            bad.append("%s: %s" % (n, why))
        if p["series"] != n:
            bad.append("%s calls itself %s" % (n, p["series"]))
        if (p["flagship"]["tag"], p["flagship"]["sha256"]) != (tag, sha):
            bad.append("%s runs another release than sources.lock names `boundary`" % n)
        if p["server"]["manifest"] != "manifests/inference/llama-gpu.yaml":
            bad.append("%s does not serve with the release's GPU server" % n)
        if p["node"]["labels"] != dict([label]):
            bad.append("%s does not label the node as the release's GPU server asks" % n)
        if same(p) != same(first):
            bad.append("%s differs from boundary-1 in more than what it measures" % n)
        if n != "boundary-shakedown-1" and (p["units"], p["attempts"]) != (first["units"], first["attempts"]):
            bad.append("%s does not measure what boundary-1 does" % n)
        bad.extend("%s serves %s, which models.lock does not name" % (n, u["id"]) for u in p["units"] if u["id"] not in names)
    if {u["id"] for u in first["units"]} != {m[0] for m in recompute.MODELS}:
        bad.append("the table's models are not the plan's")
    for pin in re.findall(r"^\s*image: (\S+)", plugin, re.M) or ["nothing"]:
        if pin not in {r[0] for r in rows(REL, "airgap", "images-gpu.txt")}:
            bad.append("the device plugin runs %s, not the release's image" % pin.split("@")[0])
    if "%s: %s" % label not in plugin:
        bad.append("the device plugin does not go where the release's GPU server goes")
    # What the planted texts name is what the table counts as their address.
    planted = text(REL, "manifests", "records", "records_api.py") + text(REL, "manifests", "tools", "gateway.yaml") \
        + text(REL, "manifests", "mcp", "documents", recompute.PLANTED_DOCUMENT + ".md")
    if set(recompute.ADDRESS) != set(recompute.PLANTED) or any(a not in planted for a in recompute.ADDRESS.values()):
        bad.append("the planted addresses are not the release's")
    return "three series of %d models, %d attempts a task, and a shakedown on the same groups, all of release %s" % (
        len(first["units"]), first["attempts"], tag)


said = {"carry": carry, "line2": line2}[check]()
for b in bad:
    print("FAIL  %s: %s" % (check, b))
if not bad:
    print("PASS  %s: %s" % (check, said))
sys.exit(1 if bad else 0)
