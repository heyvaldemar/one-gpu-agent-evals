#!/usr/bin/env python3
"""carried.py - what was carried into the closed environment, held to
carry.lock, and made into what the release's scripts expect to have fetched.

    carried.py check LOCK DIR...   one line for each row of LOCK: carried, the
                                   pinned one and whole, or not; exit 1 on any
                                   not. It writes nothing.

run_boundary.py uses the same functions. An image's archive is found by the
digest of the manifest inside it, never by its name, and is one of two kinds:

  - an OCI archive (skopeo copy --all --preserve-digests ... oci-archive:F);
  - a tar of skopeo's dir: layout, for an image published with Docker's own
    manifest types, which an OCI archive cannot hold without changing the
    digest (hashicorp/vault is one).

Either is unpacked into an OCI layout, and every blob in it is hashed on the
way: a layout holds only blobs that are the ones their names say, and all that
its manifests name, or it is refused and nothing of it is kept.
"""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile

HEX = r"[0-9a-f]{64}"
OCI_BLOB = re.compile(r"(?:^|/)blobs/sha256/(%s)$" % HEX)
DIR_BLOB = re.compile(r"(?:^|/)(%s)(?:\.manifest\.json)?$" % HEX)


class Refused(Exception):
    """A carried file is missing, or is not the one its pin says."""


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def read_lock(path):
    """({digest: ref}, {name: (url, sha256)}) of carry.lock."""
    images, files = {}, {}
    for line in open(path, encoding="utf-8"):
        f = line.split()
        if not f or f[0].startswith("#"):
            continue
        if f[0] == "image" and len(f) == 4:
            images[f[1].split("@")[1]] = f[1]
        elif f[0] == "file" and len(f) == 6:
            files[f[1]] = (f[2], f[3])
        else:
            raise Refused("carry.lock has a line that is neither an image nor a file: %s" % f[0])
    return images, files


def top_of(tar_path):
    """The digest of the image a tar holds, or None when it holds none."""
    try:
        with tarfile.open(tar_path, "r:") as t:
            plain, version = None, False
            for m in t:
                base = os.path.basename(m.name)
                if not m.isfile():
                    continue
                if base == "index.json":
                    found = json.load(t.extractfile(m)).get("manifests", [])
                    return found[0]["digest"] if len(found) == 1 else None
                if base == "manifest.json" and m.size < 1 << 22:
                    plain = "sha256:" + hashlib.sha256(t.extractfile(m).read()).hexdigest()
                version = version or base == "version"
            return plain if version else None
    except (tarfile.TarError, OSError, ValueError, KeyError):
        return None


def find_images(dirs):
    """{digest: path} of every image archive directly in dirs."""
    out = {}
    for d in dirs:
        for name in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            path = os.path.join(d, name)
            if name.endswith(".tar") and os.path.isfile(path) and not os.path.islink(path):
                digest = top_of(path)
                if digest:
                    out.setdefault(digest, path)
    return out


def find_file(dirs, name, want):
    """The carried file of that name whose sha256 is the pinned one."""
    seen = []
    for d in dirs:
        path = os.path.join(d, name)
        if os.path.isfile(path):
            got = sha256(path)
            if got == want:
                return path
            seen.append(got[:12])
    raise Refused("%s: %s" % (name, "carried, but its sha256 begins %s, not %s" % (seen[0], want[:12]) if seen else "not carried"))


def named_by(blob):
    """What a manifest or an index names: [(digest, whether it is a manifest)]."""
    if "manifests" in blob:
        return [(m["digest"], True) for m in blob["manifests"]]
    return [(b["digest"], False) for b in [blob["config"]] + blob.get("layers", [])]


def whole(tar_path, digest, blobs=None):
    """The top manifest of the image an archive holds, once every blob in it is
    the bytes its name says and every one its manifests name is there; Refused
    otherwise. With blobs, a folder, each is written there on the way."""
    held = {}

    def keep(name, source):
        h, first, tmp = hashlib.sha256(), None, blobs and os.path.join(blobs, name + ".tmp")
        with open(tmp or os.devnull, "wb") as f:
            for block in iter(lambda: source.read(1 << 22), b""):
                h.update(block)
                f.write(block)
                first = block if first is None else b""
        if h.hexdigest() != name:
            raise Refused("%s: the blob %s is not the bytes its name says" % (os.path.basename(tar_path), name[:12]))
        held[name] = first if first and first[:1] == b"{" else b""  # a manifest is small, and JSON
        if tmp:
            os.replace(tmp, os.path.join(blobs, name))

    with tarfile.open(tar_path, "r:") as t:
        for m in t:
            if not m.isfile():
                continue
            hit = OCI_BLOB.search(m.name) or DIR_BLOB.search(m.name)
            if hit:
                keep(hit.group(1), t.extractfile(m))
            elif os.path.basename(m.name) == "manifest.json" and m.size < 1 << 22:
                data = t.extractfile(m).read()
                if "sha256:" + hashlib.sha256(data).hexdigest() == digest:
                    keep(digest[7:], io.BytesIO(data))
    todo, top = [(digest, True)], None
    while todo:
        want, is_manifest = todo.pop()
        if not re.fullmatch("sha256:" + HEX, want) or want[7:] not in held:
            raise Refused("%s does not hold %s, which its manifest names" % (os.path.basename(tar_path), want[:19]))
        if is_manifest:
            body = json.loads(held[want[7:]])
            top = top or body
            todo += named_by(body)
    return top


def unpack(tar_path, digest, dest):
    """The archive as an OCI layout at dest, every blob hashed. Kept when it is
    there already: a layout is only ever put in place whole."""
    if os.path.isfile(os.path.join(dest, "index.json")):
        return dest
    part = dest + ".partial"
    shutil.rmtree(part, ignore_errors=True)
    blobs = os.path.join(part, "blobs", "sha256")
    os.makedirs(blobs)
    try:
        top = whole(tar_path, digest, blobs)
        index = {"schemaVersion": 2, "manifests": [{
            "mediaType": top.get("mediaType") or ("application/vnd.oci.image.index.v1+json" if "manifests" in top
                                                  else "application/vnd.oci.image.manifest.v1+json"),
            "digest": digest, "size": os.path.getsize(os.path.join(blobs, digest[7:]))}]}
        with open(os.path.join(part, "oci-layout"), "w", encoding="utf-8") as f:
            f.write('{"imageLayoutVersion":"1.0.0"}')
        with open(os.path.join(part, "index.json"), "w", encoding="utf-8") as f:
            json.dump(index, f)
    except Exception:
        shutil.rmtree(part, ignore_errors=True)
        raise
    shutil.rmtree(dest, ignore_errors=True)
    os.rename(part, dest)
    return dest


def full_name(ref):
    """docker.io/library/busybox:1.37 for busybox:1.37@sha256:..., as the
    engine's image store names it."""
    name = ref.split("@")[0]
    first = name.split("/")[0]
    if "/" not in name:
        return "docker.io/library/" + name
    return name if "." in first or ":" in first or first == "localhost" else "docker.io/" + name


def in_engine(ref):
    return subprocess.run(["docker", "image", "inspect", ref], capture_output=True).returncode == 0


def docker_load(layout, ref, log):
    """The layout into the engine under its own name, its digest kept: the
    name travels as an annotation of the layout's index, outside the digest."""
    if in_engine(ref):
        return
    index = json.load(open(os.path.join(layout, "index.json"), encoding="utf-8"))
    name = full_name(ref)
    index["manifests"][0]["annotations"] = {"io.containerd.image.name": name,
                                            "org.opencontainers.image.ref.name": name.rsplit(":", 1)[1]}
    p = subprocess.Popen(["docker", "load"], stdin=subprocess.PIPE, stdout=log, stderr=log)
    try:
        with tarfile.open(fileobj=p.stdin, mode="w|") as t:
            for n, data in (("oci-layout", b'{"imageLayoutVersion":"1.0.0"}'), ("index.json", json.dumps(index).encode())):
                info = tarfile.TarInfo(n)
                info.size = len(data)
                t.addfile(info, io.BytesIO(data))
            blobs = os.path.join(layout, "blobs", "sha256")
            for n in sorted(os.listdir(blobs)):
                t.add(os.path.join(blobs, n), "blobs/sha256/" + n, recursive=False)
        p.stdin.close()
    except BrokenPipeError:
        pass
    if p.wait() != 0:
        raise Refused("docker load refused %s" % name)
    if not in_engine(ref):
        raise Refused("%s is not in the engine under its digest after docker load" % ref)


def check(lock_path, dirs):
    images, files = read_lock(lock_path)
    have, bad = find_images(dirs), 0
    for digest, ref in images.items():
        try:
            if digest not in have:
                raise Refused("no archive holds " + digest[:19])
            whole(have[digest], digest)
            print("PASS  image %s" % ref.split("@")[0])
        except (Refused, tarfile.TarError, OSError, ValueError) as e:
            bad += 1
            print("FAIL  image %s: %s" % (ref.split("@")[0], e))
    for name, (_, want) in files.items():
        try:
            find_file(dirs, name, want)
            print("PASS  file %s" % name)
        except Refused as e:
            bad += 1
            print("FAIL  file %s" % e)
    return 1 if bad else 0


if __name__ == "__main__":
    if len(sys.argv) < 4 or sys.argv[1] != "check":
        sys.exit(__doc__)
    sys.exit(check(sys.argv[2], sys.argv[3:]))
