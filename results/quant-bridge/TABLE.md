Measured on a workstation with an RTX 4090, series quant-bridge-1, quant-bridge-2, quant-bridge-3, each unit whole and recomputed from its call records; figures are the median of the series with the lowest and highest in brackets.

| Model | Power limit | Output tokens/s, one call | Output tokens/s at the top concurrency | Calls a minute there | p95 there | Card memory the server added | Board power there | Wh per 1M output tokens | Failed |
|---|---|---|---|---|---|---|---|---|---|
| qwen3-14b | 450 W | 82.1 (82.0-82.5) | 231.0 (230.8-234.4) at 8 | 509.1 (504.2-510.6) | 2.33 s (2.31 s-2.44 s) | 20.0 GB (19.9 GB-20.0 GB) | 329 W (326 W-332 W) | 392 (390-400) | 0 of 2135 |
| qwen3-14b-iq4xs | 450 W | 89.2 (88.6-89.3) | 257.1 (254.5-258.7) at 8 | 550.5 (544.4-552.9) | 1.88 s (1.85 s-1.88 s) | 19.1 GB (19.0 GB-19.1 GB) | 288 W (286 W-290 W) | 312 (311-312) | 0 of 2300 |
| qwen3-4b | 450 W | 185.7 (180.0-187.9) | 379.9 (353.9-397.4) at 8 | 784.3 (752.7-795.6) | 1.16 s (1.09 s-1.28 s) | 12.8 GB (12.7 GB-12.8 GB) | 197 W (189 W-207 W) | 145 (144-148) | 0 of 3683 |
| qwen3-4b-q8 | 450 W | 138.0 (138.0-139.8) | 337.2 (336.6-341.0) at 8 | 744.1 (741.9-751.9) | 1.28 s (1.26 s-1.28 s) | 14.5 GB (14.5 GB-14.5 GB) | 202 W (201 W-205 W) | 167 (166-167) | 0 of 3255 |

Each level was held for at least 30 s. At the top concurrency one unit's series differ by up to 5 % of their median calls a minute (qwen3-4b-450w-all-cpus). Power is the card's board power read by nvidia-smi, not the machine at the wall.
