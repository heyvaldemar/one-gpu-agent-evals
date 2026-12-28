# What size costs within one family

**The question:** what a larger model of the same family costs on one card, in speed, memory and energy.

Granite 4.0 1B and Granite 4.1 3B and 8B, all three in Q4_K_M from IBM's own repositories (`models.lock`), on the flagship's CUDA server at 450 W, all server CPUs, concurrency 1, 2, 4 and 8. Three series on three days from one plan each (`workstation/plans/granite-curve-1.json` to `-3.json`). [TABLE.md](TABLE.md) is computed by `scripts/recompute.py units` from the record of every call, and CI computes it again on every change (`tests/recompute.sh`).

**What holds in all three series:** each larger model cost more energy for the same output: a million output tokens took about 100, 140 and 270 Wh of board power at concurrency 8 for the 1B, the 3B and the 8B, in that order in every series.

Read it with this:

- Each level was held for 30 seconds. At concurrency 8 one unit's series differ by up to 12 % in calls a minute. A difference smaller than a column's spread is not a difference this table shows: at concurrency 8 the 1B and the 3B serve calls a minute within each other's spread, and this table does not tell them apart there.
- The 1B is from the Granite 4.0 release and the 3B and the 8B from 4.1, so the step from 1B to 3B changes the release as well as the size.
- The energy per million output tokens counts the reading of each question as well: at concurrency 8 a call here sent 636 prompt tokens and got 21 to 24 back, so most of each call's tokens are read, not written. The figures hold for short answers to long questions; they are not comparable with a load whose answers are long, nor with the other lines' tables, whose calls differ.
- The memory is what each series' server added to the card: its peak less the reading before the server started.
- Power is the card's board power read by nvidia-smi, not the machine at the wall.
- Speed, memory and energy only: the quality of the answers was not measured here, so nothing in this table says that one size answers better or worse than another.
