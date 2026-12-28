# How far the card's power limit can come down

**The question, for whoever pays for the hardware:** how many watts can be taken off an RTX 4090 serving an agent before it serves less.

gpt-oss-20b (MXFP4, `models.lock`) on the flagship's CUDA server, power limits of 450, 400, 350, 300, 250 and 200 W, all server CPUs, concurrency 1, 2, 4 and 8. Three series on three days from one plan each (`workstation/plans/power-curve-1.json` to `-3.json`). [TABLE.md](TABLE.md) is computed by `scripts/recompute.py units` from the record of every call, and CI computes it again on every change (`tests/recompute.sh`).

**What holds in all three series:** from 450 W down to 250 W the card gave the same output tokens a second at concurrency 8, every limit within 3 % of 450 W in each series, and at 250 W drew about 45 W less at the board (246 W against 286 to 294 W); at 200 W it gave 11 to 12 % fewer in each series.

Read it with this:

- Each level was held for 30 seconds. At concurrency 8 one unit's series differ by up to 13 % in calls a minute, which is why the sentence above is about output tokens a second, whose series differ by about 3 % at most. A difference smaller than a column's spread is not a difference this table shows.
- With a 450 W limit the card drew at most 294 W at concurrency 8: limits of 300 W and above were not reached in these series.
- Power is the card's board power read by nvidia-smi, not the machine at the wall. The CPU, memory and the rest of the machine are not in it.
- Speed only: the quality of the answers was not measured here.
