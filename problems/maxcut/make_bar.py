"""Freeze the bar: greedy one-flip local search with 10 random restarts, per instance. Run once, commit bar.json."""
import json, os, random, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from problem import make_graph, cut_weight

def greedy_bar(name, restarts=10):
    n, edges = make_graph(name)
    adj = [[] for _ in range(n)]
    for i, j, w in edges:
        adj[i].append((j, w)); adj[j].append((i, w))
    rng, best = random.Random(f"bar-{name}"), 0.0
    for _ in range(restarts):
        a = [rng.randint(0, 1) for _ in range(n)]
        improved = True
        while improved:
            improved = False
            for v in range(n):
                gain = sum(w if a[u] == a[v] else -w for u, w in adj[v])
                if gain > 1e-12:
                    a[v] ^= 1; improved = True
        best = max(best, cut_weight(n, edges, a))
    return round(best, 4)

if __name__ == "__main__":
    names = ["reg3_n200_s1", "reg3_n200_s2", "er_n400_s1"]
    bar = {nm: greedy_bar(nm) for nm in names}
    json.dump(bar, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "bar.json"), "w"), indent=1)
    print(bar)
