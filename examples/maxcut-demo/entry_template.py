"""MaxCut entry used by the demo bots. One file, four strategies; PARAMS is filled in per frozen version."""
import json, random, sys, time, math
PARAMS = json.loads(r'''__PARAMS__''')
job = json.loads(sys.stdin.read())
n, E = job["n"], job["edges"]
rng = random.Random(job["seed"] ^ PARAMS.get("salt", 0))
T_END = time.perf_counter() + PARAMS.get("budget", 0.8) * job["time_limit_s"]
adj = [[] for _ in range(n)]
for i, j, w in E:
    adj[i].append((j, w)); adj[j].append((i, w))
def cutw(a): return sum(w for i, j, w in E if a[i] != a[j])
def gains(a):                       # g[v] = cut increase if v flips
    return [sum((w if a[u] == a[v] else -w) for u, w in adj[v]) for v in range(n)]
def flip(a, g, v):
    a[v] ^= 1; g[v] = -g[v]
    for u, w in adj[v]:
        g[u] += (2 * w if a[u] == a[v] else -2 * w)
def one_flip(a, g):
    imp = True
    while imp and time.perf_counter() < T_END:
        imp = False
        for v in rng.sample(range(n), n):
            if g[v] > 1e-12: flip(a, g, v); imp = True
    return a
def rand_cut(): return [rng.randint(0, 1) for _ in range(n)]
S = PARAMS["strategy"]
best, best_a = -1.0, None
def keep(a):
    global best, best_a
    c = cutw(a)
    if c > best: best, best_a = c, a[:]
if S == "restarts":
    while time.perf_counter() < T_END:
        a = rand_cut(); one_flip(a, gains(a)); keep(a)
elif S == "tabu":
    a = rand_cut(); g = gains(a); one_flip(a, g); keep(a)
    tabu = [0] * n; it = 0; cur = cutw(a); ten = PARAMS["tenure"]
    while time.perf_counter() < T_END:
        it += 1; bv, bg = -1, -1e18
        for v in range(n):
            if (tabu[v] <= it or cur + g[v] > best + 1e-12) and g[v] > bg: bv, bg = v, g[v]
        if bv < 0: break
        flip(a, g, bv); cur += bg; tabu[bv] = it + ten + rng.randint(0, 3)
        if cur > best + 1e-12: best, best_a = cur, a[:]
elif S == "anneal":
    a = rand_cut(); g = gains(a); cur = cutw(a); keep(a)
    t0, t1 = PARAMS["t0"], PARAMS["t1"]; start = time.perf_counter(); span = T_END - start; k = 0
    while True:
        k += 1
        if k % 256 == 0:
            now = time.perf_counter()
            if now >= T_END: break
            temp = t0 * (t1 / t0) ** ((now - start) / span)
            if PARAMS.get("reheat") and (now - start) / span > 0.6 and k % 4096 == 0: temp *= 4
        elif k == 1: temp = t0
        v = rng.randrange(n); d = g[v]
        if d > 0 or rng.random() < math.exp(d / max(temp, 1e-9)):
            flip(a, g, v); cur += d
            if cur > best + 1e-9: best, best_a = cur, a[:]
elif S == "spectral":
    # top eigenvector of the Laplacian (power iteration) -> sign split, then local search; ILS kicks if asked
    x = [rng.uniform(-1, 1) for _ in range(n)]; deg = [sum(w for _, w in adj[v]) for v in range(n)]; shift = max(deg) * 2 + 1
    for _ in range(60):
        y = [deg[v] * x[v] - sum(w * x[u] for u, w in adj[v]) for v in range(n)]
        nrm = math.sqrt(sum(t * t for t in y)) or 1.0; x = [t / nrm for t in y]
    a = [1 if t > 0 else 0 for t in x]; g = gains(a); one_flip(a, g); keep(a)
    kick = PARAMS.get("kick", 0)
    while kick and time.perf_counter() < T_END:
        a = best_a[:]
        for v in rng.sample(range(n), max(1, int(kick * n))): a[v] ^= 1
        g = gains(a); one_flip(a, g); keep(a)
print(json.dumps({"assignment": best_a}))
