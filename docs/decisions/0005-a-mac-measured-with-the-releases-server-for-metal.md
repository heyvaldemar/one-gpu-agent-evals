# 5. A Mac, measured with the release's server for Metal

- Status: accepted
- Date: 2026-12-01

## Context

Line 1 measures the flagship's server, load generator and weights on one kind of hardware after another. A MacBook Pro with an M4 Pro (14 CPU cores, a 20-core GPU, 48 GB of memory the CPU and the GPU share) is a kind that many teams already have on a desk. People ask whether such a laptop could serve the flagship's agent instead of a card.

Three of the rules for the station do not carry over to it as written. The flagship ships its server as a CUDA image and a CPU image, and a container on macOS cannot reach Apple's GPU, so there is no released server to run on Metal. The station's closed environment (ADR 3) is a Hyper-V guest with no network, and the Mac has no such environment. And the station reads the card's power from nvidia-smi, while macOS gives no per-GPU board power without root.

## Decision

- **The server** is llama.cpp's own macOS arm64 release of tag b11429, the tag of the flagship's pinned CUDA image (`images.lock`): `llama-b11429-bin-macos-arm64.tar.gz` from ggml-org/llama.cpp's GitHub release, built by that project's CI. `mac/fetch-llama.sh` downloads it and deletes it unless its sha256 is `740288ec6887be94280a5dfa25b5e23a78285cab104519e6c7e218904ee82459`, the digest GitHub lists for that asset. A Mac plan pins the same sha256. Before any unit, the runner holds the unpacked directory to the archive file for file and link for link, with nothing added, because `llama-server` loads its Metal and ggml libraries from beside it. The server's own `--version` goes into the series. Another tag is a new pin, and its series is a new series.
- **The arguments** are the release's GPU server's, held by `scripts/validate.sh plan` as on the station, with two exceptions the runner applies and records in each unit's manifest. The model's path is the Mac's own file. `--host` is 127.0.0.1 in place of 0.0.0.0, because a Mac on a home network should not offer the server to it.
- **The weights** are the same files by the sha256 `models.lock` pins. The load is the flagship's `capacity.py`, unchanged, through `loadgen/calls.py`, run by a Python 3.13 of the plan's, the station client's version. Every level is recomputed from its call records, and a unit is done whole or measured again whole, as on the station (`mac/run_series.py` reuses its code).
- **Not a closed environment, but a quiet one, measured.** Before each unit the runner checks that the Mac is on mains power, that Low Power Mode is off, that the one-minute load is at or below the plan's limit, and that the GPU is at or below the plan's limit with no server running. An open page that animates, a video or another model all show up there. It also checks that no virtual machine runs beside the series (colima, lima, Docker Desktop, UTM, Parallels). It writes the five busiest processes into the manifest, under the allowlist below. The one-minute load still carries the unit before for a while, so a Mac that is only busy or loaded is waited for, up to the plan's `max_wait_s`, and the wait goes into the manifest. A unit that still fails, or fails on power, Low Power Mode or a virtual machine, is skipped with the reason, not measured. On the Mac's first run (1 December) two units were skipped this way, on a load of 3.17 and 3.04 left by the unit before. That run was measured before the GPU check existed and with a browser page animating beside it, so it is kept as a shakedown and never published. Each manifest says the Mac is not a closed environment.
- **Power.** The runner reads three values every 500 ms, without root, through `ioreg`: the whole machine's input at the adapter (`SystemPowerIn`, in mW), the GPU's utilization and the GPU's memory in use. The input is the whole machine's draw. It is published as that, and never beside a card's board power as if the two were the same quantity. The same read gives the battery's charge, current and power. An adapter smaller than the load holds the input at its own limit and the battery gives the rest: the first series ran on a 65 W adapter and stayed at about 63 W. So every manifest says whether its unit drew on the battery, and a unit that did is never used for a cost per token.
- **Where it lives.** Everything for a series is under `/Users/Shared/bench`, a path with no user's name in it: the repository at the plan's commit, the verified release, the weights, the server, the Python and the series. Results go to a private store, as the station's do (ADR 1), and are published only after review. Before the push, `mac/series-job.sh` holds every file to `scripts/private_check.py` and to `mac/names_check.sh`, which fails closed. The check stops on any of the Mac's host and computer names in any case, also inside another word, and on the user's name as a word or in a home path or an address. A series it stops stays unpushed for review. The job commits as m4pro-runner, in UTC, never under an identity git would make up from the account and the host name. The manifest records the busiest processes only by names on an allowlist (the system's, the common browsers, the virtual machines), and any other name as "other".

## Consequences

- A Mac number and a station number come from the same release, the same load generator and the same weights, and are recomputed the same way. They differ in the server's backend (Metal against CUDA, from one llama.cpp commit), the client's Python (native against a container), the power that can be measured, and the isolation.
- A Mac's number says "measured on a MacBook Pro with an M4 Pro". It names neither the machine nor its owner.
- Moving to a new llama.cpp tag moves `images.lock`, `mac/fetch-llama.sh`'s tag and sha256, and every Mac plan's pin, together.

## Alternatives

- **llama.cpp from Homebrew, or built here from the tag.** Homebrew is rejected because it builds whichever tag is current, with its own options. A build from the tag on the Mac gives a binary whose hash nobody else can reproduce or check in advance. llama.cpp's own release asset of the same tag has a digest anyone can check.
- **MLX (mlx-lm).** Apple's own stack may be faster on this hardware. It is not the flagship's server and does not read the same weights, so it would answer a different question. It can become a row of its own later, and it is never mixed into line 1.
- **The CPU image in a Linux VM.** Rejected: that measures a VM's CPU and leaves out the GPU, which is the hardware a buyer is asking about.
- **powermetrics for GPU power.** Rejected: it needs root, and a runner that holds root on someone's laptop is a worse trade than a whole-machine reading.

## How this is explained to a customer

"We ran the flagship's own server code, from the llama.cpp project's own Mac release of the same version as the CUDA image, against the same model files and the same load, and we recomputed every number from the record of each call. The Mac was on mains power and doing nothing else. Its power figure is the whole laptop at the adapter, because that is what macOS reports without admin rights, so it is not comparable watt for watt with a card's board power."
