"""Freeze the bar: the textbook simulator (bar_entry/) timed on every instance, median of 5, into bar.json.
Run it once on the scoring machine before the season (the bar is machine-specific), then commit bar.json."""
import json, os, statistics, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from problem import problem
INST = ["floquet_n8_c8", "floquet_n10_c8", "floquet_n12_c8", "qaoa_n8_p4", "qaoa_n10_p4", "qaoa_n12_p4", "rand_n8_d6", "rand_n10_d6", "rand_n12_d6"]
bar = {}
for i in INST:
    ms = []
    for s in range(5):
        r = problem.evaluate(os.path.join(HERE, "bar_entry"), {}, i, 1000 + s, 120)
        assert r.ok, (i, r.why)
        ms.append(r.value)
    bar[i] = round(statistics.median(ms), 1)
    print(i, bar[i], "ms")
json.dump(bar, open(os.path.join(HERE, "bar.json"), "w"), indent=1)
