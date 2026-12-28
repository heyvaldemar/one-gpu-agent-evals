# What a more compressed file changes

**The question, for an architect choosing the file to serve:** what a more compressed file of the same model changes in speed and in the card's memory.

Two pairs on the flagship's CUDA server at 450 W, all server CPUs, concurrency 1, 2, 4 and 8, 65,536 tokens of context over 8 slots: Qwen3-4B in Q4_K_M (`qwen3-4b`) and in Q8_0 (`qwen3-4b-q8`), both from Qwen's own repository; Qwen3-14B in Q4_K_M from Qwen (`qwen3-14b`) and in IQ4_XS from unsloth (`qwen3-14b-iq4xs`). The files are pinned in `models.lock`. Three series on three days from one plan each (`workstation/plans/quant-bridge-1.json` to `-3.json`). [TABLE.md](TABLE.md) is computed by `scripts/recompute.py units` from the record of every call, and CI computes it again on every change (`tests/recompute.sh`).

**What holds in all three series:** the more compressed file of each pair was faster one call at a time and took less of the card's memory: Qwen3-4B in Q4_K_M gave 29 to 36 % more output tokens a second than in Q8_0 and took about 1.8 GB less, and Qwen3-14B in IQ4_XS gave 7 to 9 % more than in Q4_K_M and took about 0.9 GB less.

Read it with this:

- Each level was held for 30 seconds. At concurrency 8 one unit's series differ by up to 5 % in calls a minute, and Qwen3-4B in Q4_K_M by 11 % in output tokens a second (353.9 to 397.4), which is why the sentence above is about one call at a time. A difference smaller than a column's spread is not a difference this table shows.
- The energy per million output tokens counts the reading of each question as well: at concurrency 8 a call here sent 615 prompt tokens and got 27 to 30 back. It is not comparable with a load whose answers are long, nor with the other lines' tables, whose calls differ.
- The memory is what each series' server added to the card: its peak less the reading before the server started, since other programs on the card changed from one series to the next. It holds the weights and the cache for the context and slots above.
- Power is the card's board power read by nvidia-smi, not the machine at the wall.
- Speed and memory only: the quality of the answers was not measured here, so nothing in this table says that one file answers better or worse than another.
