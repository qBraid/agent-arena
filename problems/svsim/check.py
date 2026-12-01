"""Check and time your simulator locally, exactly as the referee will (fresh angles, random Z-strings, 1e-8 check),
without spending a referee slot. Timing on a shared machine is noisy: compare against the bar in the same run.

    python problems/svsim/check.py entries/<you>/<tag>              # every circuit
    python problems/svsim/check.py entries/<you>/<tag> F12 R10      # some events
"""
import json, os, random, statistics, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from problem import problem
INST = {f"{f}{n}": f"{k}_n{n}_{d}" for f, k, d in (("F", "floquet", "c8"), ("Q", "qaoa", "p4"), ("R", "rand", "d6"))
        for n in (8, 10, 12)}
entry = sys.argv[1] if len(sys.argv) > 1 else sys.exit(__doc__)
keys = sys.argv[2:] or list(INST)
for k in keys:
    inst, ms, why = INST[k], [], ""
    for r in range(3):
        res = problem.evaluate(entry, {}, inst, random.randrange(10**9), 120)
        if not res.ok:
            why = res.why; break
        ms.append(res.value)
    if why:
        print(f"{k:4} FAIL  {why}"); continue
    m = statistics.median(ms); bar = problem.bar_table.get(inst)
    print(f"{k:4} ok    {m:7.0f} ms   {bar / m:5.2f}x the frozen bar ({bar:.0f} ms)" if bar else f"{k:4} ok {m:.0f} ms")
