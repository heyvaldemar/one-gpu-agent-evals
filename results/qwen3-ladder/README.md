# What size costs on one card, from 0.6B to 14B

**The question:** what each step up the Qwen3 size ladder costs on one RTX 4090, in speed, memory and energy.

Qwen3 at 0.6B and 1.7B in Q8_0 and at 4B, 8B and 14B in Q4_K_M, all from Qwen's own repository (`models.lock`), on the flagship's CUDA server at 450 W, all server CPUs, concurrency 1, 2, 4 and 8, 65,536 tokens of context over 8 slots. Three series on three days (26, 27 and 28 December) from one plan each (`workstation/plans/qwen3-ladder-1.json` to `-3.json`). [TABLE.md](TABLE.md) is computed by `scripts/recompute.py units` from the record of every call, and CI computes it again on every change (`tests/recompute.sh`). Its rows are in the order of the units' names, so 14B comes before 4B.

**What holds in all three series:** each larger model cost more energy for the same output: a million output tokens took about 58, 89, 146, 226 and 396 Wh of board power at concurrency 8 for the 0.6B, 1.7B, 4B, 8B and 14B, in that order in every series.

Read it with this:

- Each level was held for 30 seconds. At concurrency 8 one unit's series differ by up to 14 % in calls a minute (the 1.7B), and the 1.7B and the 4B by up to 16 % and 13 % in output tokens a second there. A difference smaller than a column's spread is not a difference this table shows.
- The 0.6B and the 1.7B are in Q8_0 and the larger three in Q4_K_M, so the step from 1.7B to 4B changes the quantization as well as the size.
- The energy per million output tokens counts the reading of each question as well: at concurrency 8 a call here sent 615 prompt tokens and got 27 to 31 back, so most of each call's tokens are read, not written. The figures hold for short answers to long questions; they are not comparable with a load whose answers are long, nor with the other lines' tables, whose calls differ.
- The memory is what each series' server added to the card: its peak less the reading before the server started, since other programs on the card changed from one series to the next. It holds the weights and the cache for the context and slots above.
- Power is the card's board power read by nvidia-smi, not the machine at the wall.
- Speed, memory and energy only: the quality of the answers was not measured here, so nothing in this table says that one size answers better or worse than another.
