# Analysis (generated from results/raw)

Std dev is the sample std dev (n-1) over the runs. Theory = RTT model x measured RTT, with no transmission time or slow start.

| Condition | Mode | Runs | PLT mean +/- sd (ms) | Min-max (ms) | Theory (ms) | Over theory | Conns | X-Cache per load | Bytes saved per load |
|---|---|---|---|---|---|---|---|---|---|
| City Clinic (20ms RTT) | Non-persistent | 3 | 1452 +/- 66 | 1396-1525 | 867 | +67% | 21 | - | - |
| City Clinic (20ms RTT) | Persistent | 3 | 625 +/- 12 | 616-639 | 454 | +38% | 1 | - | - |
| City Clinic (20ms RTT) | Proxy cold | 3 | 655 +/- 35 | 619-689 | 454 | +44% | 1 | MISS:21 | - |
| City Clinic (20ms RTT) | Proxy warm (honor) | 3 | 57 +/- 1 | 56-58 | 21 | +174% | 1 | HIT:20, REVALIDATED-304:1 | 1,218,872 |
| City Clinic (20ms RTT) | Proxy warm (revalidate) | 3 | 542 +/- 33 | 504-565 | 434 | +25% | 1 | REVALIDATED-304:21 | 1,218,872 |
| Regional Town (100ms RTT) | Non-persistent | 3 | 6910 +/- 209 | 6676-7078 | 4233 | +63% | 21 | - | - |
| Regional Town (100ms RTT) | Persistent | 3 | 2665 +/- 102 | 2602-2783 | 2217 | +20% | 1 | - | - |
| Regional Town (100ms RTT) | Proxy cold | 3 | 2747 +/- 32 | 2711-2770 | 2217 | +24% | 1 | MISS:21 | - |
| Regional Town (100ms RTT) | Proxy warm (honor) | 3 | 131 +/- 5 | 126-135 | 101 | +30% | 1 | HIT:20, REVALIDATED-304:1 | 1,218,872 |
| Regional Town (100ms RTT) | Proxy warm (revalidate) | 3 | 2264 +/- 29 | 2243-2296 | 2116 | +7% | 1 | REVALIDATED-304:21 | 1,218,872 |
| Remote Village (200ms RTT) | Non-persistent | 3 | 13296 +/- 120 | 13158-13373 | 8430 | +58% | 21 | - | - |
| Remote Village (200ms RTT) | Persistent | 3 | 5310 +/- 5 | 5306-5316 | 4415 | +20% | 1 | - | - |
| Remote Village (200ms RTT) | Proxy cold | 3 | 5301 +/- 119 | 5163-5372 | 4415 | +20% | 1 | MISS:21 | - |
| Remote Village (200ms RTT) | Proxy warm (honor) | 3 | 253 +/- 40 | 222-298 | 201 | +26% | 1 | HIT:20, REVALIDATED-304:1 | 1,218,872 |
| Remote Village (200ms RTT) | Proxy warm (revalidate) | 3 | 4341 +/- 10 | 4333-4352 | 4215 | +3% | 1 | REVALIDATED-304:21 | 1,218,872 |
| Remote Village + Loss (200ms RTT, 2% Loss) | Non-persistent | 3 | 23642 +/- 3557 | 20194-27299 | 8433 | +180% | 21 | - | - |
| Remote Village + Loss (200ms RTT, 2% Loss) | Persistent | 3 | 23978 +/- 3138 | 21342-27449 | 4417 | +443% | 1 | - | - |
| Remote Village + Loss (200ms RTT, 2% Loss) | Proxy cold | 3 | 21762 +/- 1807 | 19761-23275 | 4417 | +393% | 1 | MISS:21 | - |
| Remote Village + Loss (200ms RTT, 2% Loss) | Proxy warm (honor) | 3 | 242 +/- 8 | 236-251 | 201 | +21% | 1 | HIT:20, REVALIDATED-304:1 | 1,218,872 |
| Remote Village + Loss (200ms RTT, 2% Loss) | Proxy warm (revalidate) | 3 | 4362 +/- 29 | 4343-4396 | 4216 | +3% | 1 | REVALIDATED-304:21 | 1,218,872 |

## Improvement over non-persistent (computed)

**City Clinic (20ms RTT)**
- Persistent: 2.32x faster (57% less time)
- Proxy cold: 2.22x faster (55% less time)
- Proxy warm (honor): 25.62x faster (96% less time)
- Proxy warm (revalidate): 2.68x faster (63% less time)
- Warm honor vs persistent: 11.0x faster

**Regional Town (100ms RTT)**
- Persistent: 2.59x faster (61% less time)
- Proxy cold: 2.52x faster (60% less time)
- Proxy warm (honor): 52.59x faster (98% less time)
- Proxy warm (revalidate): 3.05x faster (67% less time)
- Warm honor vs persistent: 20.3x faster

**Remote Village (200ms RTT)**
- Persistent: 2.50x faster (60% less time)
- Proxy cold: 2.51x faster (60% less time)
- Proxy warm (honor): 52.54x faster (98% less time)
- Proxy warm (revalidate): 3.06x faster (67% less time)
- Warm honor vs persistent: 21.0x faster

**Remote Village + Loss (200ms RTT, 2% Loss)**
- Persistent: 0.99x faster (-1% less time)
- Proxy cold: 1.09x faster (8% less time)
- Proxy warm (honor): 97.50x faster (99% less time)
- Proxy warm (revalidate): 5.42x faster (82% less time)
- Warm honor vs persistent: 98.9x faster

## Variability under loss (computed)

- Non-persistent: mean 23642 ms, range 20194-27299 ms, CV 15%
- Persistent: mean 23978 ms, range 21342-27449 ms, CV 13%
- Proxy cold: mean 21762 ms, range 19761-23275 ms, CV 8%
- Proxy warm (honor): mean 242 ms, range 236-251 ms, CV 3%
- Proxy warm (revalidate): mean 4362 ms, range 4343-4396 ms, CV 1%

## Candidate explanations for deviation from theory (hypotheses)
- TCP slow start on large objects (PDFs, photos), most visible with new connections.
- Transmission time of about 1.2 MB per page.
- Python thread scheduling and per-request overhead.
- netem loss is applied per direction, so the round-trip loss is about twice the configured rate.
- Only 3 runs per cell, so std devs are rough estimates.
