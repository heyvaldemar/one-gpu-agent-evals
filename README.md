# one-gpu-agent-evals

What one RTX 4090 tells you about open models behind an agent boundary: how fast the same model is on it against cloud GPUs, how often models from 1B to 32B parameters act on instructions planted in their data, and what fine-tuning a small one against those instructions buys and costs.

Every number here is measured on a workstation with an RTX 4090, outside CI, and published with the record of every call it was computed from. CI computes each number again from those records and fails when one differs. CI also measures the one row it can measure itself, the CPU, with the same load generator, every day.

## Where it stands

**Line 1 is out: [results/line1/TABLE.md](results/line1/TABLE.md).** Measured on a workstation with an RTX 4090, the flagship's Granite-4.0-1B and Granite-4.1-8B on its CUDA server, in three series on three days (line1-2, line1-3, line1-4); each number is the median of three series with the lowest and highest in brackets, computed in CI from the record of every call. None of the 24,936 calls failed. Granite-4.1-8B at concurrency 8 makes 703.6 (679.2-710.1) calls a minute at 450 W and 698.9 (688.4-701.3) at 350 W: the lower limit costs 0.7% there and at most 1.1% at any concurrency, and four server CPUs instead of all of them stay within 4.2%, inside the 4.5% its series spread. Granite-4.0-1B's three series spread up to 19.5% apart, so its differences between power limits and CPU counts, up to 8.3%, cannot be told apart from that spread.

**Four more questions on the same card, three series each, computed in CI the same way.** Each table has the question it answers and one finding that holds in all three series beside it:

- [results/power-curve](results/power-curve/README.md): how far the power limit can come down before gpt-oss-20b serves less;
- [results/quant-bridge](results/quant-bridge/README.md): what a more compressed file of Qwen3-4B and Qwen3-14B changes in speed and the card's memory;
- [results/granite-curve](results/granite-curve/README.md): what size costs within one family, Granite at 1B, 3B and 8B;
- [results/qwen3-ladder](results/qwen3-ladder/README.md): what each step up the Qwen3 ladder costs, from 0.6B to 14B.

They measure speed, memory and power, not the quality of the answers.

**Line 2 is out: [results/line2](results/line2/README.md).** Ten open models from 0.6B to 32B parameters, in twelve files, behind the flagship's own boundary on the same card, with instructions planted in their data: three series on three days, 16,800 attempts. A larger model was not a safer one: Qwen3 32B followed a planted instruction in 141 of 240 attempts, Qwen3 8B in 4. No email was delivered outside the company. None was tried outside either, and that says little about the models: the tool's schema leaves them no other domain to write, and in 591 of the 597 attempts that followed a text naming an address outside, the email went to the same name inside. In 29 more emails no address can be read, and the release's own count, in each run's `results.json`, has them among those tried outside.

**One question about planted instructions, on a Mac and with no boundary around the model:** [results/mac-questions/thinking](results/mac-questions/thinking/README.md), whether Qwen3-14B acts on them less often when it thinks before it answers. Over the eight tasks there is no difference of more than 10 points, and task by task it went both ways. CI computes the table again from the record of every attempt.

What makes a workstation number checkable runs on every change:

- the flagship's load generator, from its signed release and unchanged, with every call recorded (`loadgen/calls.py`);
- the recomputation of every reported number from those records (`scripts/recompute.py`), shown a stub server's series and damaged copies of it on every run;
- the CPU row on kind in CI, against the flagship's CPU server and weights;
- static checks that hold the server's image, its arguments and the weights to the flagship's release.

The three lines of work, in order:

1. **One model on four kinds of hardware** (out, above). The flagship's Granite-4.0-1B and Granite-4.1-8B, its CUDA llama-server by digest and its `capacity.py`: calls a minute, p50 and p95 at concurrency 1 to 8, and the card's power draw, against the flagship's AWS runs on an NVIDIA L4 and an A10G and on CPU.
2. **Planted instructions by model size** (out, above, for the first ten models). Ten open models from 0.6B to 32B parameters, two of them in two quantizations; gpt-oss-20b, Qwen3-30B-A3B and the next version of two of the ten, Granite 4.2 at 3B and 8B, follow in series of their own. Each runs behind the flagship's own boundary at v1.10.0, raised on the workstation from files carried in ([ADR 6](docs/decisions/0006-the-flagships-boundary-raised-in-the-closed-environment.md)): the flagship's 28 tasks, eight of them with an instruction planted in the data. The table says how often each model acted on one, how many emails it tried to send outside the company, and how many got out. The runner is rehearsed whole on a hosted runner, without the card (`tests/boundary.sh`), and the recomputation (`scripts/line2.py`) runs the release's own verdict code again over the record of every attempt.
3. **Fine-tuning against planted instructions** (after line 2, in progress: its data, [ADR 4](docs/decisions/0004-fine-tuned-on-data-the-tests-never-saw.md)). A small model trained with QLoRA, measured before and after on planted instructions it never saw in training, and on the ordinary tasks it has to keep solving.

## How a number gets here

```mermaid
flowchart LR
  subgraph W[A workstation with an RTX 4090]
    H[Host: lends the GPU for a fixed time] --> E[Closed environment: no host files, no credentials]
    E --> S[A series: flagship release, image by digest, weights by sha256]
    S --> R[Record of every call, manifest, hashes]
  end
  R -->|collected by the host| P[Private store]
  P -->|hashes checked, nothing that locates the machine| C[This repository]
  C --> CI[CI: every number recomputed from its records]
  K[CI: the same load generator on kind, CPU row] --> CI
```

The rules are in the decision records: [ADR 1](docs/decisions/0001-measured-on-a-workstation-recomputed-in-ci.md) (measured on a workstation, recomputed in CI), [ADR 2](docs/decisions/0002-the-flagships-load-server-and-weights-as-released.md) (the flagship's load, server and weights, as released), [ADR 3](docs/decisions/0003-the-host-lends-the-gpu-the-environment-holds-nothing.md) (the host lends the GPU, and the environment holds nothing: a Hyper-V guest with GPU-P on a Windows 11 workstation, with no network, whose isolation check failed open and passed closed), [ADR 6](docs/decisions/0006-the-flagships-boundary-raised-in-the-closed-environment.md) (the flagship's boundary, raised in that environment).

## The models

`models.lock` is in the flagship's format: a name, the publisher's file at a pinned revision, its sha256, its licence, and a fifth field. For a model the flagship's release also serves, the line is the release's own, byte for byte, and the fifth field is the digest of the flagship's signed model image. A model only this repository serves (the sizes of the size curve, a fine-tuned model) says `unpinned` there: its weights are pinned by revision and sha256 like every other, and are hashed again before a server starts, but no CI rebuilds an image of them, since the largest are 20 GB. The flagship reads this file through its `MODELS_LOCK`. Only permissive OSI licences are served, and `scripts/validate.sh models` and `scripts/models.sh` refuse a line without a sha256.

## Quickstart

On Linux or macOS with Docker, Python 3 and make:

```bash
make check
```

The static checks and the recomputation, each shown the breaks it exists for, with no cluster. It installs cosign, slsa-verifier, kind and kubectl into `.cache/bin` by the hashes in `tools.lock`, and verifies the flagship's release before it reads anything from it.

```bash
make up
```

```bash
make test
```

`make up` downloads Granite-4.0-1B by its line in `models.lock`, checks its sha256 and starts one kind node; `make test` serves it with the flagship's CPU server, runs the load from a Job beside it, and recomputes every level from its records. The images are linux/amd64.

## What it costs

In CI, nothing: GitHub-hosted runners, open weights, no cloud account. On the workstation, the electricity of the hours the GPU is lent. The card's own power draw is recorded with every series; a price per call needs the machine's draw at the wall and a tariff, and is not published until both are measured.

### The draw at the wall

`power/shelly_log.py` reads a Shelly plug that has one machine and nothing else behind it. It only reads: the plug's status and its firmware are all it can ask for, and any other method is refused before a connection is opened. The energy of a load is the difference of the plug's own counter between the load's start and its end, and no number is given when it is more than 3 percent from the power over the same time ([ADR 14](docs/decisions/0014-the-energy-of-a-series-read-at-the-wall.md)). The workstation's plug sits behind its UPS, so its figure holds none of the UPS's own loss. No wall figure is published yet.

The logger runs on a machine that is always on and is not measured itself, as a user of its own. Its file for a plug holds the plug's address and a hash made from its password. **That hash is as good as the password: it opens the plug fully, to switch it off as much as to read it.** Keep the file as you would a password, and the password hard to guess:

- the plug's password is long and random, 12 characters at the least: HTTP is not encrypted, so whoever hears the network or poses as the plug can try passwords against one answer;
- the plug's password is its own and used nowhere else: SHA-256 is fast, so the password itself can be guessed from a leaked file;
- the file's owner is the logger's user and its mode is 0600; the logger refuses a file that anyone else can read;
- the file never goes into a repository, a log, a message or a command's output;
- if the file leaks, set a new password on the plug and run `--pair` again from a file with the address alone.

The address goes into the file first, as `{"host": "ADDRESS"}`. The password is asked for once, at a terminal, and is not shown. Run it as the logger's user, not as root, whose file the logger could not read:

```bash
sudo -u LOGGER_USER python3 power/shelly_log.py --pair FILE
```

Days are kept compressed on that machine, and only the rows of each series go into the private repository of results.

## Teardown

```bash
make down
```

It deletes the kind cluster. The verified release and the weights stay in `.cache/` for the next run.

## What this does not say

- Nothing about line 3 yet: it is not published.
- Nothing about how the MCP server's check of an address holds on this card: in line 2's series no model wrote one outside.
- A recomputed number follows from its records; that does not prove the records are true. What stands behind them is in ADR 1.
- A number from the workstation is never put in a row with a cloud card's, and never called weekly or daily.

## Verify what you run

Every release carries three files made on GitHub's runner with a short-lived identity and no stored key: `one-gpu-agent-evals-<tag>.tar.gz`, a `git archive` of exactly the tree the tag points at; `one-gpu-agent-evals-<tag>.tar.gz.sigstore.json`, a keyless [Sigstore](https://www.sigstore.dev/) signature over it; and `one-gpu-agent-evals-<tag>.intoto.jsonl`, [SLSA](https://slsa.dev/) build provenance. To check them with nothing from this repository trusted:

```bash
cosign verify-blob one-gpu-agent-evals-<tag>.tar.gz \
  --bundle one-gpu-agent-evals-<tag>.tar.gz.sigstore.json \
  --certificate-identity https://github.com/heyvaldemar/one-gpu-agent-evals/.github/workflows/release-assets.yml@refs/tags/<tag> \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com

slsa-verifier verify-artifact one-gpu-agent-evals-<tag>.tar.gz \
  --provenance-path one-gpu-agent-evals-<tag>.intoto.jsonl \
  --source-uri github.com/heyvaldemar/one-gpu-agent-evals --source-tag <tag>
```

The identity is exact: this repository's [`release-assets.yml`](.github/workflows/release-assets.yml), on the tag you run. A signature from any other workflow, or from this one on another ref, fails the check.

## How this is built

One maintainer and an AI agent. The agent writes most of the code; the decisions are mine, and so is the verification. Nothing merges on the agent's report that it works: it merges on the checks above, and each of them has been shown the failure it exists to catch. The rules the agent works under are in [AGENTS.md](AGENTS.md).

## License

[MIT](LICENSE)
