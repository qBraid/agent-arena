"""Example problem: fastest exact statevector simulation of small rx/rz/rzz circuits (8 to 12 qubits, CPU).

A small, CPU-only cousin of a GPU simulator race: the circuits are the same kinds (a kicked-Ising "floquet" circuit
and QAOA MaxCut), the gates are only rx, rz and rzz, and the answer must be exact.

Entry protocol: a folder with `entry.py`. The referee runs `python entry.py` in a child process and writes one JSON
object to its stdin:
    {"n": 12,
     "gates": [["rx", q, p], ["rz", q, p], ["rzz", q1, q2, p], ...],     # p indexes the parameter vector
     "params": [[theta_0, theta_1, ...], ...],                          # a batch of B parameter sets
     "observables": [[q, ...], ...]}                                    # Z-strings, e.g. [3] = Z3, [0, 5] = Z0 Z5
The entry prints {"values": [[<Z-string expectation> for each observable] for each parameter set]}.
Conventions (Qiskit): rx(t) = exp(-i t X / 2), rz(t) = exp(-i t Z / 2), rzz(t) = exp(-i t Z Z / 2); qubit q is bit q
of the basis-state index; the state starts in |0...0>.

The value is the wall time of the whole child process in ms (lower is better), so start-up counts too. Every round
has fresh angles (nominal x (1 + u), u uniform in +-5 %, from the round's seed) and fresh random Z-strings, and the
referee checks three of the B sets against its own simulation to 1e-8 absolute: a wrong value fails the round.
The bar is a textbook numpy simulator (`bar_entry/entry.py`, gate by gate with tensordot), frozen in bar.json.
"""
import json, os, random, sys
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from arena.problem import Problem, Result, run_entry

HERE = os.path.dirname(os.path.abspath(__file__))
BATCH = {8: 128, 10: 64, 12: 32}
TOL = 1e-8


def circuit(name: str):
    """Deterministic circuit from its name: floquet_n<N>_c<cycles>, qaoa_n<N>_p<depth> or rand_n<N>_d<depth>."""
    kind, n, d = name.split("_")
    n, d = int(n[1:]), int(d[1:])
    rng = random.Random(name)
    gates, nominal = [], []

    def g(op, *qs, theta):
        gates.append([op, *qs, len(nominal)]); nominal.append(theta)
    if kind == "floquet":                   # ring plus chords, transverse kicks, disordered fields
        edges = [(i, (i + 1) % n) for i in range(n)] + [(i, (i + n // 2) % n) for i in range(0, n // 2, 2)]
        h = [rng.uniform(0.2, 0.9) for _ in range(n)]
        for _ in range(d):
            for q in range(n): g("rx", q, theta=0.6 + 0.05 * rng.random())
            for a, b in edges: g("rzz", a, b, theta=-1.1 + 0.1 * rng.random())
            for q in range(n): g("rz", q, theta=h[q])
    elif kind == "qaoa":                    # MaxCut on a random 3-regular graph
        while True:
            stubs = [v for v in range(n) for _ in range(3)]; rng.shuffle(stubs)
            edges = [(stubs[i], stubs[i + 1]) for i in range(0, len(stubs), 2)]
            if all(a != b for a, b in edges) and len({tuple(sorted(e)) for e in edges}) == len(edges):
                break
        for q in range(n): g("rx", q, theta=np.pi / 2)
        for layer in range(d):
            gam, bet = 0.4 + 0.3 * layer / d, 0.7 - 0.4 * layer / d
            for a, b in edges: g("rzz", a, b, theta=gam * rng.uniform(0.9, 1.1))
            for q in range(n): g("rx", q, theta=bet)
    elif kind == "rand":                    # disordered kicked Ising on a random graph (neither a ring nor regular)
        edges = set()
        while len(edges) < int(1.4 * n):
            a, b = rng.sample(range(n), 2); edges.add((min(a, b), max(a, b)))
        edges = sorted(edges)
        for _ in range(d):
            for q in range(n): g("rx", q, theta=rng.uniform(0.3, 1.2))
            for a, b in edges: g("rzz", a, b, theta=rng.uniform(-1.4, 1.4))
            for q in range(n): g("rz", q, theta=rng.uniform(-1.0, 1.0))
    else:
        raise ValueError(name)
    return n, gates, nominal, edges


def simulate(n, gates, params, observables):
    """The referee's own simulator (trusted, batched, diagonal gates fused). params: (B, P) array."""
    params = np.asarray(params, float); B, N = len(params), 1 << n
    idx = np.arange(N); z = [1 - 2 * ((idx >> q) & 1) for q in range(n)]
    psi = np.zeros((B, N), complex); psi[:, 0] = 1
    ph = np.zeros((B, N))
    for gt in gates:
        if gt[0] == "rx":
            if ph.any():
                psi *= np.exp(1j * ph); ph[:] = 0
            q, t = gt[1], params[:, gt[2]]
            c, s = np.cos(t / 2)[:, None, None], np.sin(t / 2)[:, None, None]
            v = psi.reshape(B, N >> (q + 1), 2, 1 << q)
            a, b = v[:, :, 0, :].copy(), v[:, :, 1, :].copy()
            v[:, :, 0, :] = c * a - 1j * s * b
            v[:, :, 1, :] = -1j * s * a + c * b
        elif gt[0] == "rz":
            ph -= params[:, gt[2]][:, None] / 2 * z[gt[1]]
        else:
            ph -= params[:, gt[3]][:, None] / 2 * (z[gt[1]] * z[gt[2]])
    psi *= np.exp(1j * ph)
    p = np.abs(psi) ** 2
    return [[float(p[b] @ np.prod([z[q] for q in o], axis=0)) for o in observables] for b in range(B)]


def round_inputs(n, gates, nominal, edges, seed):
    rng = np.random.default_rng(seed)
    B = BATCH[n]
    params = np.asarray(nominal) * (1 + rng.uniform(-0.05, 0.05, size=(B, len(nominal))))
    obs = [[q] for q in range(n)] + [[a, b] for a, b in edges]
    for _ in range(8):                      # fresh random Z-strings: the full final state is needed
        w = int(rng.integers(1, n + 1))
        obs.append(sorted(rng.choice(n, size=w, replace=False).tolist()))
    return params, obs


class SVSim(Problem):
    def __init__(self):
        p = os.path.join(HERE, "bar.json")
        self.bar_table = json.load(open(p)) if os.path.exists(p) else {}

    def bar(self, event, instance):
        return self.bar_table[instance]

    def evaluate(self, entry_dir, event, instance, seed, timeout_s):
        n, gates, nominal, edges = circuit(instance)
        params, obs = round_inputs(n, gates, nominal, edges, seed)
        stdin = json.dumps({"n": n, "gates": gates, "params": params.tolist(), "observables": obs})
        rc, out, err, ms = run_entry([sys.executable, "entry.py"], stdin, timeout_s, entry_dir, mem_mb=4096)
        if rc != 0:
            return Result(False, why=f"exit {rc}: {(err.strip().splitlines() or ['?'])[-1][:200]}")
        try:
            vals = np.asarray(json.loads(out)["values"], float)
        except Exception as e:
            return Result(False, why=f"bad output: {e}"[:200])
        if vals.shape != (len(params), len(obs)):
            return Result(False, why=f"values have shape {vals.shape}, expected {(len(params), len(obs))}")
        pick = np.random.default_rng(seed + 1).choice(len(params), size=3, replace=False)
        ref = np.asarray(simulate(n, gates, params[pick], obs))
        err_max = float(np.max(np.abs(vals[pick] - ref)))
        if not err_max <= TOL:
            return Result(False, why=f"wrong values: max error {err_max:.2e} > {TOL:.0e}")
        return Result(True, value=ms, detail={"ms": round(ms, 1), "max_err": err_max, "sets": len(params),
                                              "gates": len(gates)})

    def describe(self):
        return {"name": "Statevector simulation, 8-12 qubits (CPU)", "metric": "wall ms, lower is better",
                "bar": "textbook numpy simulator (tensordot per gate)", "tolerance": TOL}


problem = SVSim()
