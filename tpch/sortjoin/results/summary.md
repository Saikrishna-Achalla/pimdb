| Query | Survivors (fraction) | Exact | Windows (MB) | Rows/step | Cmds/step | tCK/step | Scan ms | PIM ms | DV: cmds, tCK/step, scan ms | No-join tCK/step | Denorm tCK/step |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Q3 | 302,114 (0.504 %) | yes | 117,168 (3.749) | 1 | 58 | 257.2 | 0.0897 | 0.09 | 50, 223.0, 0.0778 | 182.3 | 368.8 |
| Q4 | 1,450,571 (2.418 %) | yes | 117,168 (3.749) | 1 | 74 | 324.9 | 0.1134 | 0.1137 | 74, 324.9, 0.1134 | 250.0 | 328.9 |
| Q4b | 37,929,348 (63.230 %) | yes | 0 (0.0) | 1 | 50 | 250.0 | 0.0872 | 0.0876 | 50, 250.0, 0.0872 |  |  |
| Q5 | 366,425 (0.611 %) | yes | 117,168 (3.749) | 2 | 74 | 396.6 | 0.1384 | 0.1387 | 74, 396.6, 0.1384 | 254.7 | 331.9 |
| Q7 | 58,365 (0.097 %) | yes | 234,336 (7.499) | 3 | 168 | 840.1 | 0.2931 | 0.2934 | 151, 775.5, 0.2706 |  | 621.5 |
| Q7f | 58,365 (0.097 %) | yes | 234,336 (7.499) | 5 | 151 | 903.1 | 0.3151 | 0.3154 | 151, 903.1, 0.3151 |  |  |
| Q7s | 117,014 (0.195 %) | yes | 117,168 (3.749) | 2 | 91 | 475.2 | 0.1658 | 0.1661 | 83, 440.0, 0.1535 | 396.7 |  |
| Q8 | 3,638,929 (6.066 %) | yes | 117,168 (3.749) | 1 | 42 | 179.6 | 0.0626 | 0.063 | 42, 179.6, 0.0626 |  | 332.3 |
| Q10 | 1,147,084 (1.912 %) | yes | 117,168 (3.749) | 1 | 50 | 220.7 | 0.077 | 0.0773 | 42, 205.5, 0.0717 | 145.8 | 290.5 |
| Q17 | 59,986,052 (100.000 %) | yes | 0 (0.0) |  |  |  |  |  | , ,  |  |  |
| Q19 | 1,284,344 (2.141 %) | yes | 0 (0.0) | 2 | 44 | 298.1 | 0.104 | 0.1043 | 44, 298.1, 0.104 |  |  |
| Q21 | 734,523 (1.225 %) | yes | 117,168 (3.749) | 2 | 107 | 541.3 | 0.1888 | 0.1892 | 107, 541.3, 0.1888 | 468.2 | 465.9 |
| Q2 | 6,351 (0.079 %) | yes | 15,632 (0.5) | 1 | 74 | 324.3 | 0.0152 | 0.0155 | 66, 289.6, 0.0136 | 253.5 |  |
| Q20 | 3,517 (0.044 %) | yes | 15,632 (0.5) | 1 | 74 | 324.3 | 0.0152 | 0.0155 | 66, 289.6, 0.0136 | 253.5 |  |

| Query | base | batch_cs | batch_ones | spread | spread_lc | direct | direct_mix | direct_lc | lanes8 | lanes8raw |
|---|---|---|---|---|---|---|---|---|---|---|
| Q3 | 400.7 | 352.6 | 332.0 | 324.9 | 257.2 | 368.9 | 324.9 | 223.0 | 433.9 | 540.8 |
| Q4 | 465.7 | 415.9 | 400.1 | 392.5 | 324.9 | 431.7 | 392.5 | 324.9 | 502.5 | 604.4 |
| Q4b | 271.1 | 271.1 | 250.0 | 250.0 | 250.0 | 271.1 | 250.0 | 250.0 | 250.0 |  |
| Q5 | 474.7 | 423.5 | 405.3 | 396.6 | 396.6 | 439.7 | 396.6 | 396.6 | 503.8 | 604.4 |
| Q7 | 1108.9 | 1022.7 | 997.9 | 977.8 | 840.1 | 1038.8 | 977.8 | 775.5 | 1190.2 | 1420.7 |
| Q7f | 1023.1 | 939.7 | 921.3 | 903.1 | 903.1 | 949.9 | 903.1 | 903.1 | 1108.5 |  |
| Q7s | 604.5 | 565.6 | 554.0 | 538.4 | 475.2 | 571.8 | 538.4 | 440.0 | 645.2 | 751.4 |
| Q8 | 255.5 | 211.6 | 193.0 | 179.6 | 179.6 | 224.4 | 179.6 | 179.6 | 288.4 | 390.9 |
| Q10 | 368.9 | 317.7 | 297.8 | 288.4 | 220.7 | 332.0 | 288.4 | 205.5 | 397.4 | 504.9 |
| Q19 | 316.8 | 316.8 | 298.1 | 298.1 | 298.1 | 316.8 | 298.1 | 298.1 | 298.1 |  |
| Q21 | 682.5 | 638.5 | 614.8 | 606.8 | 541.3 | 654.3 | 606.8 | 541.3 | 720.7 | 830.2 |
| Q2 | 403.0 | 362.6 | 340.3 | 324.3 | 324.3 | 365.3 | 289.6 | 289.6 | 431.2 |  |
| Q20 | 403.0 | 362.6 | 340.3 | 324.3 | 324.3 | 365.3 | 289.6 | 289.6 | 431.2 |  |

Q3 chain scans 0.0235 chain total PIM 0.1145 | GPU dim est 0.19 GPU path est 0.2904
Q4 chain scans 0.0159 chain total PIM 0.13 | GPU dim est 0.059 GPU path est 0.1831
Q5 chain scans 0.0348 chain total PIM 0.174 | GPU dim est 0.17 GPU path est 0.3191
Q7 chain scans 0.0407 chain total PIM 0.3346 | GPU dim est 0.12 GPU path est 0.4238
Q8 chain scans 0.0348 chain total PIM 0.0983 | GPU dim est 0.17 GPU path est 0.2434
Q10 chain scans 0.0159 chain total PIM 0.0937 | GPU dim est 0.059 GPU path est 0.1467
Q21 chain scans 0.0126 chain total PIM 0.2023 | GPU dim est 0.032 GPU path est 0.2316

{'query': 'Q3', 'variant': 'spread_lc', 'tck_per_step': 257.2, 'windows_per_step': 8.0, 'data_bus_busy_tck': 50, 'data_bus_use': 0.194, 'window_bus_tck': 16.0, 'window_share_of_step': 0.062, 'cmd_bus_use': 0.451, 'window_GBps_per_channel': 1.743, 'window_GBps_total': 41.83}
{'query': 'Q3', 'variant': 'direct_lc', 'tck_per_step': 223.0, 'windows_per_step': 8.0, 'data_bus_busy_tck': 50, 'data_bus_use': 0.224, 'window_bus_tck': 16.0, 'window_share_of_step': 0.072, 'cmd_bus_use': 0.448, 'window_GBps_per_channel': 2.01, 'window_GBps_total': 48.25}
{'query': 'Q4', 'variant': 'spread_lc', 'tck_per_step': 324.9, 'windows_per_step': 8.0, 'data_bus_busy_tck': 50, 'data_bus_use': 0.154, 'window_bus_tck': 16.0, 'window_share_of_step': 0.049, 'cmd_bus_use': 0.455, 'window_GBps_per_channel': 1.38, 'window_GBps_total': 33.12}
{'query': 'Q4', 'variant': 'direct_lc', 'tck_per_step': 324.9, 'windows_per_step': 8.0, 'data_bus_busy_tck': 50, 'data_bus_use': 0.154, 'window_bus_tck': 16.0, 'window_share_of_step': 0.049, 'cmd_bus_use': 0.455, 'window_GBps_per_channel': 1.38, 'window_GBps_total': 33.12}
{'query': 'Q4b', 'variant': 'spread_lc', 'tck_per_step': 250.0, 'windows_per_step': 0.0, 'data_bus_busy_tck': 34, 'data_bus_use': 0.136, 'window_bus_tck': 0.0, 'window_share_of_step': 0.0, 'cmd_bus_use': 0.4, 'window_GBps_per_channel': 0.0, 'window_GBps_total': 0.0}
{'query': 'Q4b', 'variant': 'direct_lc', 'tck_per_step': 250.0, 'windows_per_step': 0.0, 'data_bus_busy_tck': 34, 'data_bus_use': 0.136, 'window_bus_tck': 0.0, 'window_share_of_step': 0.0, 'cmd_bus_use': 0.4, 'window_GBps_per_channel': 0.0, 'window_GBps_total': 0.0}
{'query': 'Q5', 'variant': 'spread_lc', 'tck_per_step': 396.6, 'windows_per_step': 8.0, 'data_bus_busy_tck': 50, 'data_bus_use': 0.126, 'window_bus_tck': 16.0, 'window_share_of_step': 0.04, 'cmd_bus_use': 0.373, 'window_GBps_per_channel': 1.131, 'window_GBps_total': 27.13}
{'query': 'Q5', 'variant': 'direct_lc', 'tck_per_step': 396.6, 'windows_per_step': 8.0, 'data_bus_busy_tck': 50, 'data_bus_use': 0.126, 'window_bus_tck': 16.0, 'window_share_of_step': 0.04, 'cmd_bus_use': 0.373, 'window_GBps_per_channel': 1.131, 'window_GBps_total': 27.13}
{'query': 'Q7', 'variant': 'spread_lc', 'tck_per_step': 840.1, 'windows_per_step': 16.0, 'data_bus_busy_tck': 74, 'data_bus_use': 0.088, 'window_bus_tck': 32.0, 'window_share_of_step': 0.038, 'cmd_bus_use': 0.4, 'window_GBps_per_channel': 1.067, 'window_GBps_total': 25.62}
{'query': 'Q7', 'variant': 'direct_lc', 'tck_per_step': 775.5, 'windows_per_step': 16.0, 'data_bus_busy_tck': 72, 'data_bus_use': 0.093, 'window_bus_tck': 32.0, 'window_share_of_step': 0.041, 'cmd_bus_use': 0.389, 'window_GBps_per_channel': 1.156, 'window_GBps_total': 27.75}
{'query': 'Q7f', 'variant': 'spread_lc', 'tck_per_step': 903.1, 'windows_per_step': 16.0, 'data_bus_busy_tck': 72, 'data_bus_use': 0.08, 'window_bus_tck': 32.0, 'window_share_of_step': 0.035, 'cmd_bus_use': 0.334, 'window_GBps_per_channel': 0.993, 'window_GBps_total': 23.83}
{'query': 'Q7f', 'variant': 'direct_lc', 'tck_per_step': 903.1, 'windows_per_step': 16.0, 'data_bus_busy_tck': 72, 'data_bus_use': 0.08, 'window_bus_tck': 32.0, 'window_share_of_step': 0.035, 'cmd_bus_use': 0.334, 'window_GBps_per_channel': 0.993, 'window_GBps_total': 23.83}
{'query': 'Q7s', 'variant': 'spread_lc', 'tck_per_step': 475.2, 'windows_per_step': 8.0, 'data_bus_busy_tck': 52, 'data_bus_use': 0.109, 'window_bus_tck': 16.0, 'window_share_of_step': 0.034, 'cmd_bus_use': 0.383, 'window_GBps_per_channel': 0.943, 'window_GBps_total': 22.64}
{'query': 'Q7s', 'variant': 'direct_lc', 'tck_per_step': 440.0, 'windows_per_step': 8.0, 'data_bus_busy_tck': 52, 'data_bus_use': 0.118, 'window_bus_tck': 16.0, 'window_share_of_step': 0.036, 'cmd_bus_use': 0.377, 'window_GBps_per_channel': 1.019, 'window_GBps_total': 24.46}
{'query': 'Q8', 'variant': 'spread_lc', 'tck_per_step': 179.6, 'windows_per_step': 8.0, 'data_bus_busy_tck': 50, 'data_bus_use': 0.278, 'window_bus_tck': 16.0, 'window_share_of_step': 0.089, 'cmd_bus_use': 0.468, 'window_GBps_per_channel': 2.497, 'window_GBps_total': 59.93}
{'query': 'Q8', 'variant': 'direct_lc', 'tck_per_step': 179.6, 'windows_per_step': 8.0, 'data_bus_busy_tck': 50, 'data_bus_use': 0.278, 'window_bus_tck': 16.0, 'window_share_of_step': 0.089, 'cmd_bus_use': 0.468, 'window_GBps_per_channel': 2.497, 'window_GBps_total': 59.93}
{'query': 'Q10', 'variant': 'spread_lc', 'tck_per_step': 220.7, 'windows_per_step': 8.0, 'data_bus_busy_tck': 50, 'data_bus_use': 0.227, 'window_bus_tck': 16.0, 'window_share_of_step': 0.072, 'cmd_bus_use': 0.453, 'window_GBps_per_channel': 2.031, 'window_GBps_total': 48.75}
{'query': 'Q10', 'variant': 'direct_lc', 'tck_per_step': 205.5, 'windows_per_step': 8.0, 'data_bus_busy_tck': 50, 'data_bus_use': 0.243, 'window_bus_tck': 16.0, 'window_share_of_step': 0.078, 'cmd_bus_use': 0.409, 'window_GBps_per_channel': 2.182, 'window_GBps_total': 52.37}
{'query': 'Q19', 'variant': 'spread_lc', 'tck_per_step': 298.1, 'windows_per_step': 0.0, 'data_bus_busy_tck': 38, 'data_bus_use': 0.127, 'window_bus_tck': 0.0, 'window_share_of_step': 0.0, 'cmd_bus_use': 0.295, 'window_GBps_per_channel': 0.0, 'window_GBps_total': 0.0}
{'query': 'Q19', 'variant': 'direct_lc', 'tck_per_step': 298.1, 'windows_per_step': 0.0, 'data_bus_busy_tck': 38, 'data_bus_use': 0.127, 'window_bus_tck': 0.0, 'window_share_of_step': 0.0, 'cmd_bus_use': 0.295, 'window_GBps_per_channel': 0.0, 'window_GBps_total': 0.0}
{'query': 'Q21', 'variant': 'spread_lc', 'tck_per_step': 541.3, 'windows_per_step': 8.0, 'data_bus_busy_tck': 52, 'data_bus_use': 0.096, 'window_bus_tck': 16.0, 'window_share_of_step': 0.03, 'cmd_bus_use': 0.395, 'window_GBps_per_channel': 0.828, 'window_GBps_total': 19.88}
{'query': 'Q21', 'variant': 'direct_lc', 'tck_per_step': 541.3, 'windows_per_step': 8.0, 'data_bus_busy_tck': 52, 'data_bus_use': 0.096, 'window_bus_tck': 16.0, 'window_share_of_step': 0.03, 'cmd_bus_use': 0.395, 'window_GBps_per_channel': 0.828, 'window_GBps_total': 19.88}
{'query': 'Q2', 'variant': 'spread_lc', 'tck_per_step': 324.3, 'windows_per_step': 8.0, 'data_bus_busy_tck': 50, 'data_bus_use': 0.154, 'window_bus_tck': 16.0, 'window_share_of_step': 0.049, 'cmd_bus_use': 0.456, 'window_GBps_per_channel': 1.382, 'window_GBps_total': 33.18}
{'query': 'Q2', 'variant': 'direct_lc', 'tck_per_step': 289.6, 'windows_per_step': 8.0, 'data_bus_busy_tck': 50, 'data_bus_use': 0.173, 'window_bus_tck': 16.0, 'window_share_of_step': 0.055, 'cmd_bus_use': 0.456, 'window_GBps_per_channel': 1.548, 'window_GBps_total': 37.15}
{'query': 'Q20', 'variant': 'spread_lc', 'tck_per_step': 324.3, 'windows_per_step': 8.0, 'data_bus_busy_tck': 50, 'data_bus_use': 0.154, 'window_bus_tck': 16.0, 'window_share_of_step': 0.049, 'cmd_bus_use': 0.456, 'window_GBps_per_channel': 1.382, 'window_GBps_total': 33.18}
{'query': 'Q20', 'variant': 'direct_lc', 'tck_per_step': 289.6, 'windows_per_step': 8.0, 'data_bus_busy_tck': 50, 'data_bus_use': 0.173, 'window_bus_tck': 16.0, 'window_share_of_step': 0.055, 'cmd_bus_use': 0.456, 'window_GBps_per_channel': 1.548, 'window_GBps_total': 37.15}
