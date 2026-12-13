"""
Performance tests for ev_can.py
Run ev_can.py first (full 20 s run), then:   python perf_test.py
Reads logs/decoded.txt, logs/capture.log, logs/capture.blf, logs/latency.csv
and prints PASS/FAIL for each test.
"""

import csv
import re
import statistics
from collections import defaultdict
from pathlib import Path

import can

LOGS = Path("logs")
PERIOD_MS = {0x100: 10, 0x200: 20, 0x300: 100, 0x400: 1000}   # from DB in ev_can.py
COUNTER_IDS = (0x100, 0x200)                                   # messages with a rolling counter
EXPECTED_FRAMES = 3220     # 20 s: 2000 + 1000 + 200 + 20
FRAME_TOLERANCE = 10       # "about" 3220: allow startup/shutdown edge frames
TIMING_TOL_MS = 2.0
LATENCY_LIMIT_MS = 5.0

results = []

def report(name, passed, detail):
    results.append(passed)
    print(f"[{'PASS' if passed else 'FAIL'}] {name}\n       {detail}\n")


# ---- 1. Dropped frames: counter must step by 1 (wraps 15 -> 0) ----
line_re = re.compile(r"^\s*([\d.]+) s \|\s*\S+\s+0x([0-9A-F]{3}).*\[ctr=(\d+)\]")
counters = defaultdict(list)
for line in open(LOGS / "decoded.txt"):
    m = line_re.match(line)
    if m:
        counters[int(m.group(2), 16)].append(int(m.group(3)))

gaps = {}
for cid in COUNTER_IDS:
    vals = counters[cid]
    gaps[cid] = sum(1 for a, b in zip(vals, vals[1:]) if b != (a + 1) % 16)
detail = ", ".join(f"0x{c:03X}: {len(counters[c])} frames, {gaps[c]} gaps" for c in COUNTER_IDS)
report("Dropped frames (counter steps by 1)", sum(gaps.values()) == 0, detail)


# ---- 2. Log consistency: same frame count in all 3 logs ----
n_decoded = sum(1 for l in open(LOGS / "decoded.txt") if l.strip())
n_candump = sum(1 for l in open(LOGS / "capture.log") if l.strip())
n_blf = sum(1 for _ in can.BLFReader(str(LOGS / "capture.blf")))
counts = {"decoded.txt": n_decoded, "capture.log": n_candump, "capture.blf": n_blf}
same = len(set(counts.values())) == 1
close = abs(n_decoded - EXPECTED_FRAMES) <= FRAME_TOLERANCE
report("Log consistency", same and close,
       ", ".join(f"{k}={v}" for k, v in counts.items()) + f"  (expected ~{EXPECTED_FRAMES})")


# ---- 3. Timing: average gap between frames of the same ID ----
# Same thing Wireshark shows as frame.time_delta_displayed with filter can.id == X
times = defaultdict(list)
for line in open(LOGS / "capture.log"):
    m = re.match(r"\(([\d.]+)\) \S+ ([0-9A-F]+)#", line)
    if m:
        times[int(m.group(2), 16)].append(float(m.group(1)))

ok_all, parts = True, []
for cid, period in PERIOD_MS.items():
    deltas = [(b - a) * 1000 for a, b in zip(times[cid], times[cid][1:])]
    if not deltas:
        ok_all = False
        parts.append(f"0x{cid:03X}: no data")
        continue
    avg = statistics.mean(deltas)
    ok = abs(avg - period) <= TIMING_TOL_MS
    ok_all &= ok
    parts.append(f"0x{cid:03X}: avg {avg:.3f} ms (target {period}), "
                 f"min {min(deltas):.3f}, max {max(deltas):.3f}{'' if ok else '  <-- out of range'}")
report("Timing (avg within +-2 ms of period)", ok_all, "\n       ".join(parts))
