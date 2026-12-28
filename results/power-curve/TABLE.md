Measured on a workstation with an RTX 4090, series power-curve-1, power-curve-2, power-curve-3, each unit whole and recomputed from its call records; figures are the median of the series with the lowest and highest in brackets.

| Model | Power limit | Output tokens/s, one call | Output tokens/s at the top concurrency | Calls a minute there | p95 there | Card memory the server added | Board power there | Wh per 1M output tokens | Failed |
|---|---|---|---|---|---|---|---|---|---|
| gpt-oss-20b | 200 W | 186.7 (182.0-187.6) | 359.0 (353.8-359.6) at 8 | 275.2 (269.2-278.3) | 3.38 s (3.19 s-3.81 s) | 13.9 GB (13.8 GB-13.9 GB) | 199 W (199 W-199 W) | 154 (153-156) | 0 of 1328 |
| gpt-oss-20b | 250 W | 191.7 (188.6-192.6) | 401.1 (395.8-403.9) at 8 | 316.4 (280.8-321.7) | 3.39 s (2.94 s-3.39 s) | 13.9 GB (13.9 GB-13.9 GB) | 246 W (246 W-247 W) | 171 (169-173) | 0 of 1384 |
| gpt-oss-20b | 300 W | 192.2 (191.3-192.7) | 401.7 (395.5-402.7) at 8 | 308.6 (296.7-317.0) | 3.00 s (2.86 s-3.44 s) | 13.9 GB (13.9 GB-13.9 GB) | 278 W (276 W-281 W) | 194 (192-194) | 0 of 1392 |
| gpt-oss-20b | 350 W | 188.6 (187.6-193.0) | 398.8 (395.4-400.4) at 8 | 303.8 (300.4-309.5) | 3.29 s (2.98 s-3.38 s) | 13.9 GB (13.8 GB-13.9 GB) | 287 W (286 W-288 W) | 200 (199-201) | 0 of 1385 |
| gpt-oss-20b | 400 W | 190.0 (189.6-193.7) | 409.0 (397.7-410.6) at 8 | 311.1 (303.1-314.1) | 3.14 s (3.07 s-3.22 s) | 13.9 GB (13.9 GB-13.9 GB) | 287 W (286 W-291 W) | 197 (194-201) | 0 of 1390 |
| gpt-oss-20b | 450 W | 187.5 (186.6-188.5) | 402.2 (398.9-407.0) at 8 | 297.9 (292.2-324.1) | 3.41 s (2.97 s-3.67 s) | 13.9 GB (13.8 GB-13.9 GB) | 293 W (286 W-294 W) | 200 (199-203) | 0 of 1371 |

Each level was held for at least 30 s. At the top concurrency one unit's series differ by up to 13 % of their median calls a minute (gpt-oss-20b-250w-all-cpus). Power is the card's board power read by nvidia-smi, not the machine at the wall.
