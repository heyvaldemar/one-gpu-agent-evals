#!/usr/bin/env bash
# kind_gpu_probe.sh OUT [--test] - can a kind node in the closed environment
# run a pod on the GPU the host lends it? A probe, never published.
#
# Line 2 measures models at the flagship's real boundary, which runs on kind,
# and the inference gateway's row needs four vLLM pods on the card; both need
# a kind node whose pods reach the GPU. In a GPU-P guest the card is not a PCI
# device but /dev/dxg with the driver's libraries under /usr/lib/wsl, which
# Docker reaches through the CDI spec nvidia-ctk wrote. This probe tries, step
# by step, and records every step whether it passes or not:
#
#   isolation   the isolation check passes (ADR 3)
#   tools       kind and kubectl are the ones tools.lock pins
#   gpu         nvidia-smi, /dev/dxg and the CDI spec in the environment
#   docker-gpu  the flagship's CUDA server image sees the card through Docker
#   images      the node, CUDA and device plugin images are here, no pull
#   cluster     one kind node, with /dev/dxg, /usr/lib/wsl, the CDI spec and
#               the binaries its hooks call mounted in, labelled as a GPU node
#   node        what the node's containerd says about CDI
#   load        the CUDA and device plugin images loaded into the node
#   digest      whether the node finds the CUDA image by its digest, as the
#               flagship's and the gateway's manifests name it
#   libs        where NVML loads from, asked in the node and in a pod with
#               the plugin's mounts: the library under the driver root and
#               /usr/lib/wsl at its own path, ldd and nvidia-smi -L for each
#               (a finding, not a failure: 24.11 the plugin could not load NVML)
#   plugin-*    NVIDIA's device plugin (the gateway's v0.20.1) with one CDI
#               strategy, /usr/lib/wsl mounted at its own path, and whether
#               the node then offers nvidia.com/gpu
#   pod-*       a pod asking for nvidia.com/gpu runs the CUDA image's
#               --list-devices, and whether it names the card
#
# And what the flagship's boundary needs of this environment beside the GPU,
# asked before line 2's runner relies on it. Findings, not failures: PASS or
# NO, and the verdict stays the GPU's.
#
#   inventory   the tools the release's scripts call, with their versions, and
#               which are not here; the disks, and where Docker keeps its data
#   firewall    the rules scripts/airgap.sh close sets, on kind's bridge:
#               before them the node reaches a stand-in outside
#               (workstation/boundary/outside.sh) and a listener on the host,
#               with them neither, and kubectl still works
#   netpol      kindnet enforces a NetworkPolicy here: a pod reaches another,
#               stops when a policy denies it, and reaches it again after
#   imagevolume a pod mounts an image as a volume, as the model servers do
#   server-*    the flagship's GPU server as its manifest runs it (user 65532,
#               read-only root, no capabilities, a 12Gi memory limit), with one
#               slot of 8192 tokens, for each of MODELS found in MODELS_DIR:
#               ready, one answer, the card's memory, the pod's peak memory
#   dockerd     after the cluster is gone: a second Docker engine on the line
#               2 disk in place of the environment's own, which is stopped for
#               it and started again; the environment's disk is too small for
#               the models' images
#
# The cluster is deleted however the probe ends, and only this probe's
# cluster. Nothing in OUT is overwritten: OUT must not exist. --test runs it
# on a machine with no GPU (tests/kind_gpu_probe.sh): the isolation check,
# the tool pins and every GPU step are skipped and recorded as skipped.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${1:?usage: kind_gpu_probe.sh OUT [--test]}"
TEST=0; [ "${2:-}" = --test ] && TEST=1
if [ -e "$OUT" ]; then echo "REFUSED  $OUT exists: a probe never writes over another"; exit 1; fi
mkdir -p "$OUT"
OUT="$(cd "$OUT" && pwd)"
CLUSTER=kindgpu-probe
NODE="$CLUSTER-control-plane"
PROBES="${PROBES:-/etc/portfolio/probes}"
MODELS_DIR="${MODELS_DIR:-/srv/line2/models}"
MODELS="${MODELS:-qwen3-0.6b-q8 qwen3-32b-iq4xs granite-4.0-h-small}"
DOCKER_ON_LINE2="${DOCKER_ON_LINE2:-/srv/line2/docker-probe}"
OUTSIDE="$ROOT/workstation/boundary/outside.sh"
PYTHON_IMAGE="$(sed -n 's/^PYTHON_IMAGE=//p' "$ROOT/images.lock")"
NODE_IMAGE="$(sed -n 's/^KIND_NODE_IMAGE=//p' "$ROOT/images.lock")"
CUDA_IMAGE="$(sed -n 's/^LLAMA_CUDA_IMAGE=//p' "$ROOT/images.lock")"
# The inference gateway's v1.4.0 pin (deploy/gpu/device-plugin.yaml).
PLUGIN_IMAGE="nvcr.io/nvidia/k8s-device-plugin:v0.20.1@sha256:d279ecdb47b252c4cd96f4224650e9808c36012f6979570c9611ddbc5b0749a7"
[ "$TEST" = 1 ] && CUDA_IMAGE="${TEST_CUDA_IMAGE:-$(sed -n 's/^PYTHON_IMAGE=//p' "$ROOT/images.lock")}"
KIND="${KIND:-kind}"; KUBECTL="${KUBECTL:-kubectl}"
export KUBECONFIG="$OUT/.kubeconfig"
first_fail=""; gpu_seen=""; cluster_up=""

record() {  # record STEP STATE SECONDS NOTE (the step's log is OUT/STEP.log)
  python3 -I - "$OUT" "$@" <<'PY'
import json, os, sys, time
out, step, state, secs, note = sys.argv[1:6]
log = os.path.join(out, step + ".log")
tail = open(log, errors="replace").read().strip().splitlines()[-12:] if os.path.exists(log) else []
row = {"step": step, "state": state, "seconds": float(secs), "note": note, "log_tail": tail,
       "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
open(os.path.join(out, "steps.jsonl"), "a").write(json.dumps(row) + "\n")
print("%-4s  %s%s" % (state, step, (": " + note) if note else ""))
PY
}
step() {  # step NAME NOTE CMD... : run CMD with its output in OUT/NAME.log
  local name="$1" note="$2" t0 rc; shift 2
  t0="$(date +%s)"
  "$@" >"$OUT/$name.log" 2>&1; rc=$?
  if [ "$rc" = 0 ]; then record "$name" PASS "$(( $(date +%s) - t0 ))" "$note"
  else record "$name" FAIL "$(( $(date +%s) - t0 ))" "$note (exit $rc)"; [ -n "$first_fail" ] || first_fail="$name"; fi
  return "$rc"
}
skip() { record "$1" SKIP 0 "$2"; }
teardown() {
  firewall_rules -D 2>/dev/null
  bash "$OUTSIDE" down
  "$KIND" delete cluster --name "$CLUSTER" >"$OUT/teardown.log" 2>&1
  docker rmi kindgpu-probe/cuda:local kindgpu-probe/device-plugin:local kindgpu-probe/python:local >>"$OUT/teardown.log" 2>&1
  rm -f "$KUBECONFIG"
}
# The rules the release's scripts/airgap.sh close sets, on kind's bridge.
firewall_rules() {  # firewall_rules -I|-D
  local br t; br="$(docker network inspect kind -f '{{.Id}}' 2>/dev/null | cut -c1-12)"; [ -n "$br" ] || return 1
  for t in iptables ip6tables; do
    sudo "$t" "$1" DOCKER-USER -i "br-$br" ! -o "br-$br" -j REJECT || return 1
    sudo "$t" "$1" INPUT -i "br-$br" -m conntrack --ctstate NEW -j REJECT || return 1
  done
}
finish() {
  teardown
  if [ "$TEST" = 1 ]; then skip dockerd "--test: the machine's own Docker stays"
  elif [ -n "$cluster_up" ] && [ -d "$(dirname "$DOCKER_ON_LINE2")" ]; then info dockerd "a second Docker engine on the line 2 disk, and the environment's own back after it" dockerd_there; fi
  python3 -I - "$OUT" "$TEST" "$first_fail" "$gpu_seen" "$NODE_IMAGE" "$CUDA_IMAGE" "$PLUGIN_IMAGE" <<'PY'
import hashlib, json, os, sys, time
out, test, first_fail, gpu_seen, node, cuda, plugin = sys.argv[1:]
steps = [json.loads(l) for l in open(os.path.join(out, "steps.jsonl"))] if os.path.exists(os.path.join(out, "steps.jsonl")) else []
verdict = ("a pod on the kind node saw the GPU (%s)" % gpu_seen) if gpu_seen else \
          ("no pod on the kind node saw the GPU; first step that failed: %s" % (first_fail or "none"))
json.dump({"probe": "kind-gpu", "test": test == "1", "verdict": verdict, "images": {"node": node, "cuda": cuda, "plugin": plugin},
           "steps": [{k: s[k] for k in ("step", "state", "seconds", "note")} for s in steps],
           "ended": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, open(os.path.join(out, "manifest.json"), "w"), indent=2)
names = sorted(n for n in os.listdir(out) if n != "SHA256SUMS" and not n.startswith("."))
with open(os.path.join(out, "SHA256SUMS"), "w") as f:
    for n in names:
        f.write("%s  %s\n" % (hashlib.sha256(open(os.path.join(out, n), "rb").read()).hexdigest(), n))
print("VERDICT  " + verdict)
PY
  sync
  # On the workstation the probe passes when a pod saw the card; under --test,
  # when no step that ran failed.
  if [ -n "$gpu_seen" ] || { [ "$TEST" = 1 ] && [ -z "$first_fail" ]; }; then exit 0; fi
  exit 1
}
trap finish EXIT

info() {  # info NAME NOTE CMD...: like step, but a negative answer is a finding, not a failure
  local name="$1" note="$2" t0; shift 2; t0="$(date +%s)"
  if "$@" >"$OUT/$name.log" 2>&1; then record "$name" PASS "$(( $(date +%s) - t0 ))" "$note"
  else record "$name" NO "$(( $(date +%s) - t0 ))" "$note"; fi
}
# The environment's Docker is stopped, one with its data on the line 2 disk
# takes its socket, runs a container from an image carried in, and stops; the
# environment's own is started again and must still hold the image.
dockerd_there() {
  local ok=1 pid cpid _ d="$DOCKER_ON_LINE2" image=kindgpu-probe/dockerd:local
  if [ -e "$d" ]; then echo "$d exists: not this probe's"; return 1; fi
  docker tag "$PYTHON_IMAGE" "$image" && docker save -o "$OUT/.python.tar" "$image" || return 1
  mkdir -p "$d/run"
  echo '{}' >"$d/daemon.json"
  # A containerd of its own beside the environment's: dockerd would otherwise
  # find the environment's and keep the images on the environment's disk.
  printf 'version = 3\nroot = "%s"\nstate = "%s"\ndisabled_plugins = ["io.containerd.cri.v1.images", "io.containerd.cri.v1.runtime", "io.containerd.grpc.v1.cri"]\n[grpc]\n  address = "%s"\n' \
    "$d/containerd" "$d/run/containerd" "$d/run/containerd.sock" >"$d/containerd.toml"
  systemctl stop docker.socket docker.service || return 1
  nohup containerd --config "$d/containerd.toml" >"$OUT/containerd-line2.txt" 2>&1 </dev/null &
  cpid=$!
  for _ in $(seq 1 30); do [ -S "$d/run/containerd.sock" ] && break; sleep 1; done
  nohup dockerd --config-file "$d/daemon.json" --containerd "$d/run/containerd.sock" --data-root "$d/data" \
    --exec-root "$d/run/docker" --pidfile "$d/run/docker.pid" -H unix:///var/run/docker.sock >"$OUT/dockerd-line2.txt" 2>&1 </dev/null &
  pid=$!
  for _ in $(seq 1 60); do docker info >/dev/null 2>&1 && break; sleep 1; done
  docker info --format 'driver {{.Driver}}, root {{.DockerRootDir}}, server {{.ServerVersion}}' \
    && docker load -i "$OUT/.python.tar" && docker run --rm --network none "$image" python3 -c 'print("a container ran on it")' && ok=0
  du -sh "$d/containerd" "$d/data"; df -h "$d"
  kill "$pid"; wait "$pid" 2>/dev/null; kill "$cpid"; wait "$cpid" 2>/dev/null
  rm -f "$OUT/.python.tar"
  systemctl start docker.socket docker.service || return 1
  for _ in $(seq 1 60); do docker info >/dev/null 2>&1 && break; sleep 1; done
  docker image inspect -f 'the environment has its own Docker back: {{.Id}}' "$PYTHON_IMAGE" || return 1
  docker rmi "$image"
  rm -rf "$d"
  return "$ok"
}
# What the release's scripts call on the host. Missing ones are listed last.
inventory() {
  local t missing=""
  for t in awk base64 bash cosign curl docker getent helm ip ip6tables iptables jq kind kubectl openssl oras python3 sed sha256sum sudo sysctl tar; do
    if command -v "$t" >/dev/null 2>&1; then echo "$t: $(command -v "$t")"; else missing="$missing $t"; fi
  done
  docker buildx version 2>&1 | head -1
  iptables --version; sudo -n true && echo "sudo without a password"
  sysctl fs.inotify.max_user_instances fs.inotify.max_user_watches net.ipv4.ip_forward
  docker info --format 'docker {{.ServerVersion}}, {{.Driver}}, data in {{.DockerRootDir}}'
  grep -E '^Mem(Total|Available)' /proc/meminfo; df -h / /srv /srv/line2 2>/dev/null
  zcat /proc/config.gz 2>/dev/null | grep -E '^CONFIG_(NETFILTER_NETLINK_QUEUE|NFT_QUEUE|NETFILTER_XT_MATCH_CONNTRACK|IP_NF_TARGET_REJECT|IP6_NF_TARGET_REJECT|NFT_REJECT|VETH|NET_NS|OVERLAY_FS|DM_SNAPSHOT)='
  echo "not here:${missing:- none}"; [ -z "$missing" ]
}

# isolation, tools
if [ "$TEST" = 1 ]; then skip isolation "--test"; else
  step isolation "" python3 -I "$ROOT/workstation/isolation_check.py" series "$PROBES" \
    "$OUT/isolation-$(date -u +%Y%m%dT%H%M%SZ).json" || exit 1
fi
pinned() {  # pinned TOOL: its binary is the linux-amd64 one tools.lock pins
  local want got; want="$(awk -v t="$1" '$1 == t && $3 == "linux-amd64" {print $6}' "$ROOT/tools.lock")"
  got="$(sha256sum "$(command -v "$2")" | cut -d' ' -f1)"
  echo "$1: $(command -v "$2") sha256 $got, tools.lock $want"; [ -n "$want" ] && [ "$got" = "$want" ]
}
if [ "$TEST" = 1 ]; then skip tools "--test: the machine's own kind and kubectl"
else step tools "" bash -c "$(declare -f pinned); ROOT='$ROOT'; pinned kind '$KIND' && pinned kubectl '$KUBECTL'" || exit 1; fi

info inventory "every tool the flagship's scripts call is here" inventory

# the GPU as the environment and Docker see it
CDI_DIRS=""; HOOKS=""; CDI_HOOK=""
if [ "$TEST" = 1 ]; then skip gpu "--test: no GPU here"; skip docker-gpu "--test: no GPU here"
else
  step gpu "" bash -c 'nvidia-smi -L && ls -l /dev/dxg && ls -l /etc/cdi /var/run/cdi 2>/dev/null; (nvidia-ctk cdi list 2>/dev/null || true)' || exit 1
  # ls exits non-zero when either pattern matches nothing: list, then look at the output.
  for d in /etc/cdi /var/run/cdi; do ls "$d"/*.yaml "$d"/*.json 2>/dev/null | grep -q . && CDI_DIRS="$CDI_DIRS $d"; done
  # The binaries the spec's hooks call run in the node's namespace, so they are mounted in too.
  HOOKS="$(cat /etc/cdi/*.y*ml /etc/cdi/*.json /var/run/cdi/*.y*ml /var/run/cdi/*.json 2>/dev/null \
           | grep -oE '/usr(/local)?/bin/[A-Za-z0-9._-]+' | sort -u | while read -r p; do [ -x "$p" ] && echo "$p"; done | tr '\n' ' ')"
  # The device plugin writes its own CDI spec, whose hooks call nvidia-ctk unless told otherwise;
  # 24.11 the node had only nvidia-cdi-hook and every pod failed at runc's createContainer hook.
  for h in $HOOKS; do case "$h" in */nvidia-cdi-hook) CDI_HOOK="$h";; esac; done
  if [ -z "$CDI_HOOK" ]; then for h in $HOOKS; do case "$h" in */nvidia-ctk) CDI_HOOK="$h";; esac; done; fi
  echo "cdi dirs:$CDI_DIRS; hook binaries: ${HOOKS:-none}; plugin hook: ${CDI_HOOK:-none}" >"$OUT/cdi.txt"
  step docker-gpu "the CUDA image's --list-devices through Docker's CDI" \
    bash -c "docker run --rm --device nvidia.com/gpu=all '$CUDA_IMAGE' --list-devices 2>&1 | tee /dev/stderr | grep -qiE 'RTX|CUDA[0-9]*:'" || exit 1
fi

# images, no pull
need=("$NODE_IMAGE" "$CUDA_IMAGE" "$PYTHON_IMAGE"); [ "$TEST" = 1 ] || need+=("$PLUGIN_IMAGE")
step images "" bash -c 'for i in "$@"; do docker image inspect -f "{{.Id}} $i" "$i" || exit 1; done' _ "${need[@]}" || exit 1

# one kind node, with the GPU's paths mounted in
python3 -I - "$OUT/kind.yaml" "$NODE_IMAGE" "$TEST" "$CDI_DIRS" "$HOOKS" "$MODELS_DIR" <<'PY'
import os, sys
path, image, test, cdi, hooks, models = sys.argv[1:]
mounts = []
if test != "1":
    mounts = [("/dev/dxg", "/dev/dxg", False), ("/usr/lib/wsl", "/usr/lib/wsl", True)]
    mounts += [(d, d, True) for d in cdi.split()] + [(h, h, True) for h in hooks.split()]
    if os.path.isdir(models):
        mounts.append((models, "/probe-models", True))
lines = ["kind: Cluster", "apiVersion: kind.x-k8s.io/v1alpha4", "nodes:", "  - role: control-plane",
         "    image: " + image, "    labels:", "      inference.heyvaldemar.com/accelerator: nvidia",
         "      boundary.heyvaldemar.com/accelerator: nvidia"]
if mounts:
    lines.append("    extraMounts:")
    for h, c, ro in mounts:
        lines += ["      - hostPath: " + h, "        containerPath: " + c] + (["        readOnly: true"] if ro else [])
open(path, "w").write("\n".join(lines) + "\n")
PY
"$KIND" delete cluster --name "$CLUSTER" >/dev/null 2>&1
step cluster "" "$KIND" create cluster --name "$CLUSTER" --config "$OUT/kind.yaml" --wait 180s --kubeconfig "$KUBECONFIG" || exit 1
cluster_up=1
step node "containerd and CDI in the node" bash -c "docker exec '$NODE' containerd --version; docker exec '$NODE' sh -c 'containerd config dump | grep -n -i cdi'; docker exec '$NODE' sh -c 'ls -l /dev/dxg /usr/lib/wsl/lib 2>&1 | head -20'"

# Images into the node, each under its own reference and a local tag: pods
# here use the tag, and the digest step below asks whether the reference the
# flagship's and the gateway's manifests use survived the load.
docker tag "$CUDA_IMAGE" kindgpu-probe/cuda:local
docker tag "$PYTHON_IMAGE" kindgpu-probe/python:local
loads=("$CUDA_IMAGE=kindgpu-probe/cuda:local" "$PYTHON_IMAGE=kindgpu-probe/python:local")
if [ "$TEST" = 0 ]; then docker tag "$PLUGIN_IMAGE" kindgpu-probe/device-plugin:local; loads+=("$PLUGIN_IMAGE=kindgpu-probe/device-plugin:local"); fi
# One platform's archive each: a multi-platform image whose other platforms
# are not here fails kind's import of all of them.
load() {
  local arch tmp ref tag; arch="$(docker version -f '{{.Server.Arch}}')"; tmp="$OUT/.load"; mkdir -p "$tmp"
  for pair in "$@"; do
    ref="${pair%%=*}"; tag="${pair#*=}"
    docker save --platform "linux/$arch" -o "$tmp/image.tar" "$ref" "$tag" 2>/dev/null \
      || docker save -o "$tmp/image.tar" "$ref" "$tag" || return 1
    "$KIND" load image-archive --name "$CLUSTER" "$tmp/image.tar" || return 1
    rm -f "$tmp/image.tar"
  done
  rmdir "$tmp"
}
step load "" load "${loads[@]}" || exit 1
info digest "the node finds the CUDA image by the digest the manifests name, without a pull" \
  docker exec "$NODE" crictl inspecti -o go-template --template '{{.status.id}} {{.status.repoDigests}}' "$CUDA_IMAGE"

firewall() {
  local gw port=18099 listener rc=0
  gw="$(docker network inspect kind -f '{{range .IPAM.Config}}{{.Gateway}} {{end}}' | tr ' ' '\n' | grep -m1 -E '^[0-9.]+$')"
  bash "$OUTSIDE" up || return 1
  mkdir -p "$OUT/.empty"
  python3 -I -m http.server "$port" --bind 0.0.0.0 --directory "$OUT/.empty" >/dev/null 2>&1 & listener=$!
  sleep 1
  from_node() { docker exec "$NODE" curl -s -m 5 -o /dev/null "$1"; }
  bash "$OUTSIDE" reached docker exec "$NODE" && echo "open: the node reaches the stand-in outside" || { echo "control: the node does not reach the stand-in outside"; rc=1; }
  from_node "http://$gw:$port/" && echo "open: the node reaches a listener on the host" || { echo "control: the node does not reach the host's listener"; rc=1; }
  if firewall_rules -I; then
    if bash "$OUTSIDE" reached docker exec "$NODE"; then echo "closed: the node still reaches the stand-in outside"; rc=1; else echo "closed: the node does not reach the stand-in outside"; fi
    if from_node "http://$gw:$port/"; then echo "closed: the node still reaches the host's listener"; rc=1; else echo "closed: the node does not reach the host's listener"; fi
    bash "$OUTSIDE" reached && echo "closed: the host itself still reaches it" || { echo "control: the host lost the stand-in too"; rc=1; }
    "$KUBECTL" get --raw /readyz && echo " from the API server, through the rules" || rc=1
  else echo "the rules were not accepted"; rc=1; fi
  firewall_rules -D; kill "$listener"; bash "$OUTSIDE" down; rmdir "$OUT/.empty"
  return "$rc"
}
small_pod() {  # small_pod NAME COMMAND-JSON [VOLUME-IMAGE]
  python3 -I - "$@" <<'PY'
import json, sys
name, command = sys.argv[1], json.loads(sys.argv[2])
c = {"name": "c", "image": "kindgpu-probe/python:local", "imagePullPolicy": "Never", "command": command}
spec = {"restartPolicy": "Never", "automountServiceAccountToken": False, "terminationGracePeriodSeconds": 1, "containers": [c]}
if len(sys.argv) > 3:
    c["volumeMounts"] = [{"name": "v", "mountPath": "/carried", "readOnly": True}]
    spec["volumes"] = [{"name": "v", "image": {"reference": sys.argv[3], "pullPolicy": "Never"}}]
print(json.dumps({"apiVersion": "v1", "kind": "Pod", "metadata": {"name": name, "labels": {"app": name}}, "spec": spec}))
PY
}
netpol() {
  local ip rc=1 _
  small_pod np-server '["python3", "-I", "-m", "http.server", "8080"]' | "$KUBECTL" apply -f - || return 1
  small_pod np-client '["sleep", "3600"]' | "$KUBECTL" apply -f - || return 1
  "$KUBECTL" wait --for=condition=Ready pod/np-server pod/np-client --timeout=120s || return 1
  ip="$("$KUBECTL" get pod np-server -o jsonpath='{.status.podIP}')"
  asks() { "$KUBECTL" exec np-client -- wget -q -T 3 -O /dev/null "http://$ip:8080/"; }
  for _ in $(seq 1 20); do asks && break; sleep 1; done
  asks && echo "open: the client reaches the server" || { echo "control: the client never reached the server"; return 1; }
  echo '{"apiVersion":"networking.k8s.io/v1","kind":"NetworkPolicy","metadata":{"name":"deny"},"spec":{"podSelector":{"matchLabels":{"app":"np-server"}},"policyTypes":["Ingress"]}}' | "$KUBECTL" apply -f -
  for _ in $(seq 1 30); do asks || { rc=0; break; }; sleep 1; done
  if [ "$rc" = 0 ] && ! asks && ! asks; then echo "denied: the client no longer reaches the server"; else echo "the policy was not enforced in 30 s"; rc=1; fi
  "$KUBECTL" delete networkpolicy deny
  for _ in $(seq 1 30); do asks && break; sleep 1; done
  asks && echo "open again: the client reaches the server" || { echo "control: the client did not reach the server again"; rc=1; }
  "$KUBECTL" delete pod np-server np-client --wait=false
  return "$rc"
}
imagevolume() {
  small_pod image-volume '["ls", "-l", "/carried/usr/local/bin/python3.13"]' kindgpu-probe/python:local | "$KUBECTL" apply -f - || return 1
  local p="" _; for _ in $(seq 1 60); do p="$("$KUBECTL" get pod image-volume -o jsonpath='{.status.phase}')"; case "$p" in Succeeded|Failed) break;; esac; sleep 1; done
  "$KUBECTL" logs image-volume; "$KUBECTL" get pod image-volume -o jsonpath='{.status.containerStatuses[0].state}'; echo
  "$KUBECTL" delete pod image-volume --wait=false
  [ "$p" = Succeeded ]
}
info firewall "the flagship's rules close the node off here, and it was open before them" firewall
info netpol "a NetworkPolicy is enforced here" netpol
info imagevolume "a pod mounts an image as a volume" imagevolume

if [ "$TEST" = 1 ]; then skip server "--test: no GPU here"; skip libs "--test: no GPU here"; skip plugin "--test: no GPU here"; skip pod "--test: no GPU here"; exit 0; fi

plugin_yaml() {  # plugin_yaml STRATEGY: the gateway's DaemonSet, with the GPU-P paths and the driver root
  cat <<EOF
apiVersion: v1
kind: ConfigMap
metadata: {name: nvidia-device-plugin, namespace: kube-system}
data:
  config.yaml: |
    version: v1
    flags:
      migStrategy: none
---
apiVersion: apps/v1
kind: DaemonSet
metadata: {name: nvidia-device-plugin, namespace: kube-system}
spec:
  selector: {matchLabels: {app: nvidia-device-plugin}}
  template:
    metadata: {labels: {app: nvidia-device-plugin}}
    spec:
      automountServiceAccountToken: false
      priorityClassName: system-node-critical
      nodeSelector: {inference.heyvaldemar.com/accelerator: nvidia}
      containers:
        - name: nvidia-device-plugin
          image: kindgpu-probe/device-plugin:local
          imagePullPolicy: Never
          env:
            - {name: CONFIG_FILE, value: /config/config.yaml}
            - {name: FAIL_ON_INIT_ERROR, value: "true"}
            - {name: DEVICE_LIST_STRATEGY, value: "$1"}
            - {name: NVIDIA_DRIVER_ROOT, value: /}
            - {name: CONTAINER_DRIVER_ROOT, value: /driver-root}
            - {name: LD_LIBRARY_PATH, value: /usr/lib/wsl/lib}
            - {name: NVIDIA_CDI_HOOK_PATH, value: "${CDI_HOOK:-/usr/bin/nvidia-cdi-hook}"}
          securityContext: {privileged: true}
          volumeMounts:
            - {name: device-plugin, mountPath: /var/lib/kubelet/device-plugins}
            - {name: config, mountPath: /config, readOnly: true}
            - {name: driver-root, mountPath: /driver-root, readOnly: true}
            - {name: wsl, mountPath: /usr/lib/wsl, readOnly: true}
            - {name: cdi, mountPath: /var/run/cdi}
            - {name: dxg, mountPath: /dev/dxg}
      volumes:
        - {name: device-plugin, hostPath: {path: /var/lib/kubelet/device-plugins, type: Directory}}
        - {name: config, configMap: {name: nvidia-device-plugin}}
        - {name: driver-root, hostPath: {path: /}}
        - {name: wsl, hostPath: {path: /usr/lib/wsl, type: Directory}}
        - {name: cdi, hostPath: {path: /var/run/cdi, type: DirectoryOrCreate}}
        - {name: dxg, hostPath: {path: /dev/dxg}}
EOF
}
# What the libs step runs, in the node and in a pod: for each place NVML could
# load from, the file, ldd, and nvidia-smi -L (which loads NVML) with that
# directory first on the library path.
LIBS_SCRIPT='for d in /driver-root/usr/lib/wsl/lib /usr/lib/wsl/lib; do
  [ -d "$d" ] || { echo "== $d: absent"; continue; }
  echo "== $d"; ls -la "$d/libnvidia-ml.so.1" 2>&1; ls "$(dirname "$d")" 2>&1 | tr "\n" " "; echo
  LD_LIBRARY_PATH="$d" ldd "$d/libnvidia-ml.so.1" 2>&1 | grep -E "not found|=>" | head -8
  if [ -x "$d/nvidia-smi" ]; then o="$(LD_LIBRARY_PATH="$d" "$d/nvidia-smi" -L 2>&1)"; rc=$?; printf "%s\n" "$o" | head -3; echo "nvidia-smi exit $rc"; else echo "no nvidia-smi in $d"; fi
done'
libs_pod_yaml() {
  cat <<EOF
apiVersion: v1
kind: Pod
metadata: {name: nvml-libs, namespace: kube-system}
spec:
  restartPolicy: Never
  automountServiceAccountToken: false
  nodeSelector: {inference.heyvaldemar.com/accelerator: nvidia}
  containers:
    - name: libs
      image: kindgpu-probe/cuda:local
      imagePullPolicy: Never
      command: ["sh", "-c", "\$(LIBS)"]
      env:
        - name: LIBS
          valueFrom: {configMapKeyRef: {name: nvml-libs, key: libs.sh}}
      securityContext: {privileged: true}
      volumeMounts:
        - {name: driver-root, mountPath: /driver-root, readOnly: true}
        - {name: wsl, mountPath: /usr/lib/wsl, readOnly: true}
        - {name: dxg, mountPath: /dev/dxg}
  volumes:
    - {name: driver-root, hostPath: {path: /}}
    - {name: wsl, hostPath: {path: /usr/lib/wsl, type: Directory}}
    - {name: dxg, hostPath: {path: /dev/dxg}}
EOF
}
libs() {
  echo "### in the node"; docker exec "$NODE" sh -c "$LIBS_SCRIPT"
  echo "### in a pod with the plugin's mounts"
  printf '%s\n' "$LIBS_SCRIPT" >"$OUT/libs.sh"
  libs_pod_yaml >"$OUT/libs-pod.yaml"
  "$KUBECTL" -n kube-system create configmap nvml-libs --from-file=libs.sh="$OUT/libs.sh" >/dev/null || return 1
  "$KUBECTL" apply -f "$OUT/libs-pod.yaml" >/dev/null || return 1
  local p=""; for _ in $(seq 1 60); do p="$("$KUBECTL" -n kube-system get pod nvml-libs -o jsonpath='{.status.phase}')"; case "$p" in Succeeded|Failed) break;; esac; sleep 2; done
  "$KUBECTL" -n kube-system logs nvml-libs 2>&1
  "$KUBECTL" -n kube-system delete pod nvml-libs --wait=false >/dev/null 2>&1
  "$KUBECTL" -n kube-system delete configmap nvml-libs >/dev/null 2>&1
  [ "$p" = Succeeded ]
}
info libs "where NVML loads from, in the node and in a pod with the plugin's mounts" libs
pod_yaml() {
  cat <<EOF
apiVersion: v1
kind: Pod
metadata: {name: gpu-probe, namespace: default}
spec:
  restartPolicy: Never
  nodeSelector: {inference.heyvaldemar.com/accelerator: nvidia}
  containers:
    - name: cuda
      image: kindgpu-probe/cuda:local
      imagePullPolicy: Never
      args: ["--list-devices"]
      resources: {limits: {nvidia.com/gpu: 1}}
EOF
}
for strategy in cdi-cri cdi-annotations; do
  plugin_yaml "$strategy" >"$OUT/plugin-$strategy.yaml"
  step "plugin-$strategy" "the node offers nvidia.com/gpu" bash -c "
    '$KUBECTL' apply -f '$OUT/plugin-$strategy.yaml' &&
    '$KUBECTL' -n kube-system rollout status ds/nvidia-device-plugin --timeout=120s;
    '$KUBECTL' -n kube-system logs ds/nvidia-device-plugin --tail=60;
    for _ in \$(seq 1 30); do
      n=\$('$KUBECTL' get node '$NODE' -o jsonpath='{.status.allocatable.nvidia\.com/gpu}'); [ -n \"\$n\" ] && [ \"\$n\" != 0 ] && { echo \"allocatable nvidia.com/gpu: \$n\"; exit 0; }; sleep 2
    done; exit 1"
  if [ $? = 0 ]; then
    pod_yaml >"$OUT/pod.yaml"
    # The pod's own output goes to a file of its own: tee /dev/stderr into
    # the step's log reopens that file on Linux and truncates it, which on
    # 24.11 left the step's log empty. Beside it, the container's state, the
    # CDI devices the plugin named for it, and the node's containerd log.
    step "pod-$strategy" "a pod asking for nvidia.com/gpu names the card" bash -c "
      '$KUBECTL' apply -f '$OUT/pod.yaml' &&
      for _ in \$(seq 1 90); do p=\$('$KUBECTL' get pod gpu-probe -o jsonpath='{.status.phase}'); case \"\$p\" in Succeeded|Failed) break;; esac; sleep 2; done;
      echo \"phase: \$p\";
      '$KUBECTL' get pod gpu-probe -o jsonpath='{range .status.containerStatuses[*]}{.state}{\"\\n\"}{end}';
      '$KUBECTL' describe pod gpu-probe | tail -25;
      docker exec '$NODE' sh -c 'ls -l /var/run/cdi /etc/cdi 2>&1; journalctl -u containerd --no-pager 2>/dev/null | grep -iE \"gpu-probe|cdi|error\" | tail -20';
      '$KUBECTL' logs gpu-probe >'$OUT/pod-$strategy.out' 2>&1; echo '--- the pod says:'; cat '$OUT/pod-$strategy.out';
      grep -qiE 'RTX|CUDA[0-9]*:' '$OUT/pod-$strategy.out'" \
      && gpu_seen="device plugin with DEVICE_LIST_STRATEGY=$strategy"
    # Which binaries the hooks in the plugin's spec call, beside whether the node has them.
    docker exec "$NODE" sh -c 'for p in $(cat /var/run/cdi/*.json 2>/dev/null | grep -oE "/usr(/local)?/bin/[A-Za-z0-9._-]+" | sort -u); do
      if [ -x "$p" ]; then echo "$p present"; else echo "$p MISSING"; fi; done' >"$OUT/pod-$strategy.hooks" 2>&1
    "$KUBECTL" delete pod gpu-probe --wait=false >/dev/null 2>&1
  fi
  [ -n "$gpu_seen" ] && break
  "$KUBECTL" delete -f "$OUT/plugin-$strategy.yaml" --wait=true --timeout=60s >/dev/null 2>&1
done

# The flagship's GPU server, as manifests/inference/llama-gpu.yaml runs it at
# v1.10.0 with GPU_SLOTS=1, but for where the weights come from: here a file
# mounted into the node, there a signed image.
server_yaml() {  # server_yaml MODEL
  cat <<EOF
apiVersion: v1
kind: Pod
metadata: {name: gpu-server, namespace: default}
spec:
  restartPolicy: Never
  automountServiceAccountToken: false
  terminationGracePeriodSeconds: 5
  nodeSelector: {boundary.heyvaldemar.com/accelerator: nvidia}
  securityContext:
    runAsNonRoot: true
    runAsUser: 65532
    runAsGroup: 65532
    seccompProfile: {type: RuntimeDefault}
  containers:
    - name: llama-server
      image: kindgpu-probe/cuda:local
      imagePullPolicy: Never
      args: ["-m", "/models/$1.gguf", "--alias", "$1", "--jinja", "-c", "8192", "-np", "1", "-ngl", "99",
             "--metrics", "--cache-ram", "512", "--reasoning", "off", "--host", "0.0.0.0", "--port", "8080"]
      resources:
        requests: {cpu: 500m, memory: 2Gi}
        limits: {memory: 12Gi, nvidia.com/gpu: 1}
      readinessProbe: {httpGet: {path: /health, port: 8080}, periodSeconds: 5, failureThreshold: 60}
      securityContext:
        allowPrivilegeEscalation: false
        readOnlyRootFilesystem: true
        capabilities: {drop: [ALL]}
      volumeMounts:
        - {name: models, mountPath: /models, readOnly: true}
        - {name: tmp, mountPath: /tmp}
  volumes:
    - {name: models, hostPath: {path: /probe-models, type: Directory}}
    - {name: tmp, emptyDir: {sizeLimit: 64Mi}}
EOF
}
server() {  # server MODEL
  local rc=1 t0; t0="$(date +%s)"
  server_yaml "$1" | "$KUBECTL" apply -f - || return 1
  local state="" _
  for _ in $(seq 1 450); do
    state="$("$KUBECTL" get pod gpu-server -o jsonpath='{.status.phase} {.status.containerStatuses[0].ready}')"
    case "$state" in *true|Failed*|Succeeded*) break ;; esac
    sleep 2
  done
  echo "state: $state"
  if [ "${state#* }" = true ]; then
    echo "ready in $(( $(date +%s) - t0 )) s"
    "$KUBECTL" exec gpu-server -- curl -s -m 300 http://127.0.0.1:8080/v1/chat/completions -H 'Content-Type: application/json' \
      -d "{\"model\": \"$1\", \"messages\": [{\"role\": \"user\", \"content\": \"Name three colours.\"}], \"max_tokens\": 64, \"temperature\": 0}" \
      | tee "$OUT/server-$1.json" | grep -q '"predicted_n"' && rc=0
    head -c 1500 "$OUT/server-$1.json"; echo
  fi
  nvidia-smi --query-gpu=memory.used,memory.total,power.draw --format=csv
  "$KUBECTL" exec gpu-server -- sh -c 'cd /sys/fs/cgroup && for f in memory.max memory.peak memory.events; do echo "$f:"; cat "$f"; done'
  "$KUBECTL" get pod gpu-server -o jsonpath='{.status.containerStatuses[0]}'; echo
  "$KUBECTL" logs gpu-server --tail=40
  "$KUBECTL" delete pod gpu-server --wait=true --timeout=120s
  return "$rc"
}
if [ -n "$gpu_seen" ]; then
  for model in $MODELS; do
    if [ -f "$MODELS_DIR/$model.gguf" ]; then info "server-$model" "the flagship's GPU server answers with it, one slot, under its 12Gi limit" server "$model"
    else skip "server-$model" "its file is not in $MODELS_DIR"; fi
  done
else skip server "no pod saw the GPU"; fi
exit 0
