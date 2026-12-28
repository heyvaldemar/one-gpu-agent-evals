Measured on a workstation with an RTX 4090, series qwen3-ladder-1, qwen3-ladder-2, qwen3-ladder-3, each unit whole and recomputed from its call records; figures are the median of the series with the lowest and highest in brackets.

| Model | Power limit | Output tokens/s, one call | Output tokens/s at the top concurrency | Calls a minute there | p95 there | Card memory the server added | Board power there | Wh per 1M output tokens | Failed |
|---|---|---|---|---|---|---|---|---|---|
| qwen3-0.6b-q8 | 450 W | 338.3 (333.0-340.3) | 566.6 (563.9-578.3) at 8 | 1194.4 (1179.2-1199.1) | 0.78 s (0.76 s-0.79 s) | 8.7 GB (8.7 GB-8.7 GB) | 119 W (117 W-120 W) | 58 (58-58) | 0 of 5754 |
| qwen3-1.7b-q8 | 450 W | 242.1 (230.6-246.0) | 472.4 (447.5-522.4) at 8 | 963.8 (892.0-1022.6) | 0.98 s (0.89 s-1.08 s) | 9.9 GB (9.9 GB-9.9 GB) | 151 W (149 W-158 W) | 89 (84-92) | 0 of 4507 |
| qwen3-14b | 450 W | 82.6 (82.5-84.2) | 234.8 (233.4-235.1) at 8 | 510.6 (510.4-514.3) | 2.41 s (2.24 s-2.47 s) | 19.9 GB (19.9 GB-19.9 GB) | 333 W (330 W-335 W) | 396 (390-396) | 0 of 2153 |
| qwen3-4b | 450 W | 188.6 (180.6-189.8) | 375.3 (340.9-388.8) at 8 | 795.1 (724.8-816.2) | 1.19 s (1.12 s-1.30 s) | 12.7 GB (12.7 GB-12.7 GB) | 197 W (187 W-203 W) | 146 (145-152) | 0 of 3691 |
| qwen3-8b | 450 W | 131.2 (128.4-132.0) | 332.6 (322.4-343.2) at 8 | 729.5 (705.1-753.8) | 1.60 s (1.54 s-1.63 s) | 14.9 GB (14.9 GB-14.9 GB) | 271 W (267 W-276 W) | 226 (223-230) | 0 of 3167 |

Each level was held for at least 30 s. At the top concurrency one unit's series differ by up to 14 % of their median calls a minute (qwen3-1.7b-q8-450w-all-cpus). Power is the card's board power read by nvidia-smi, not the machine at the wall.
