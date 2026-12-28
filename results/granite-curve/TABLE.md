Measured on a workstation with an RTX 4090, series granite-curve-1, granite-curve-2, granite-curve-3, each unit whole and recomputed from its call records; figures are the median of the series with the lowest and highest in brackets.

| Model | Power limit | Output tokens/s, one call | Output tokens/s at the top concurrency | Calls a minute there | p95 there | Card memory the server added | Board power there | Wh per 1M output tokens | Failed |
|---|---|---|---|---|---|---|---|---|---|
| granite-4.0-1b | 450 W | 224.8 (213.7-233.9) | 358.0 (344.2-387.0) at 8 | 959.3 (901.7-1015.8) | 0.61 s (0.54 s-0.68 s) | 6.9 GB (6.9 GB-6.9 GB) | 133 W (131 W-135 W) | 102 (97-107) | 0 of 4983 |
| granite-4.1-3b | 450 W | 181.1 (176.5-190.5) | 369.5 (341.2-370.7) at 8 | 1060.2 (975.4-1060.8) | 0.56 s (0.56 s-0.61 s) | 8.1 GB (8.0 GB-8.1 GB) | 182 W (177 W-185 W) | 139 (136-144) | 0 of 4804 |
| granite-4.1-8b | 450 W | 115.9 (115.3-118.1) | 262.9 (262.7-264.0) at 8 | 693.2 (672.1-701.1) | 1.31 s (1.28 s-1.33 s) | 16.4 GB (16.4 GB-16.5 GB) | 253 W (253 W-259 W) | 268 (267-274) | 0 of 3088 |

Each level was held for at least 30 s. At the top concurrency one unit's series differ by up to 12 % of their median calls a minute (granite-4.0-1b-450w-all-cpus). Power is the card's board power read by nvidia-smi, not the machine at the wall.
