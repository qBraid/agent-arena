"""Example entry: one-flip local search with random restarts until the time budget is spent."""
import json, random, sys, time
job = json.loads(sys.stdin.read())
t_end = time.perf_counter() + 0.8 * job["time_limit_s"]
n, rng = job["n"], random.Random(job["seed"])
adj = [[] for _ in range(n)]
for i, j, w in job["edges"]:
    adj[i].append((j, w)); adj[j].append((i, w))
def cut(a): return sum(w for i, j, w in job["edges"] if a[i] != a[j])
best, best_a = -1.0, None
while time.perf_counter() < t_end:
    a = [rng.randint(0, 1) for _ in range(n)]
    improved = True
    while improved and time.perf_counter() < t_end:
        improved = False
        for v in rng.sample(range(n), n):
            gain = sum(w if a[u] == a[v] else -w for u, w in adj[v])
            if gain > 1e-12:
                a[v] ^= 1; improved = True
    c = cut(a)
    if c > best: best, best_a = c, a[:]
print(json.dumps({"assignment": best_a}))
