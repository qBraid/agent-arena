"""Example problem: MaxCut on random graphs, within a fixed time budget.

Entry protocol (what a player builds): a folder with `entry.py`. The referee runs `python entry.py` in a
child process and writes one JSON object to its stdin:
    {"n": 200, "edges": [[i, j, w], ...], "seed": 12345, "time_limit_s": 1.0}
The entry prints one JSON object to stdout:
    {"assignment": [0, 1, 1, 0, ...]}            # one side label per vertex
The referee recomputes the cut weight itself (the gate: a wrong-length or non-binary assignment fails), and
the entry's value is that cut weight. The seed changes every round; an entry may use it for randomisation.

The bar is a greedy one-flip local search with 10 random restarts, frozen in bar.json by make_bar.py.
"""
import json, os, random, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from arena.problem import Problem, Result, run_entry

HERE = os.path.dirname(os.path.abspath(__file__))
TIME_LIMIT_S = 1.0


def make_graph(name: str):
    """Deterministic instance from its name: reg3_n<N>_s<seed> or er_n<N>_s<seed> (weighted, p = 0.05)."""
    kind, n, s = name.split("_")
    n, s = int(n[1:]), int(s[1:])
    rng = random.Random(f"{kind}-{n}-{s}")
    edges = []
    if kind == "reg3":                       # random 3-regular via configuration model with rejection
        while True:
            stubs = [v for v in range(n) for _ in range(3)]
            rng.shuffle(stubs)
            pairs = [(stubs[i], stubs[i + 1]) for i in range(0, len(stubs), 2)]
            if all(a != b for a, b in pairs) and len({tuple(sorted(p)) for p in pairs}) == len(pairs):
                edges = [[a, b, 1.0] for a, b in pairs]
                break
    elif kind in ("er", "hid"):
        p = 0.05
        for i in range(n):
            for j in range(i + 1, n):
                if rng.random() < p:
                    edges.append([i, j, round(rng.uniform(0.1, 1.0), 4)])
    else:
        raise ValueError(name)
    return n, edges


def cut_weight(n, edges, assign):
    return sum(w for i, j, w in edges if assign[i] != assign[j])


class MaxCut(Problem):
    def __init__(self):
        p = os.path.join(HERE, "bar.json")
        self.bar_table = json.load(open(p)) if os.path.exists(p) else {}

    def hidden_instances(self, event, seed):
        rng = random.Random(seed)
        return [f"hid_n{rng.choice([300, 350, 400])}_s{rng.randrange(10**6)}" for _ in range(3)]

    def bar(self, event, instance):
        if instance not in self.bar_table:            # hidden instances: computed at close, then frozen
            from make_bar import greedy_bar
            self.bar_table[instance] = greedy_bar(instance)
        return self.bar_table[instance]

    def evaluate(self, entry_dir, event, instance, seed, timeout_s):
        n, edges = make_graph(instance)
        job = json.dumps({"n": n, "edges": edges, "seed": seed, "time_limit_s": TIME_LIMIT_S})
        rc, out, err, ms = run_entry([sys.executable, "-I", "entry.py"], job, timeout_s=TIME_LIMIT_S * 3 + 2,
                                     cwd=entry_dir)
        if rc != 0:
            return Result(False, why=f"exit {rc}: {err.strip()[-200:]}", detail={"ms": ms})
        try:
            a = json.loads(out.strip().splitlines()[-1])["assignment"]
        except Exception as e:
            return Result(False, why=f"bad output: {e}", detail={"ms": ms})
        if len(a) != n or any(x not in (0, 1) for x in a):
            return Result(False, why="assignment must be n values in {0,1}", detail={"ms": ms})
        if ms > TIME_LIMIT_S * 1e3 * 1.5:
            return Result(False, why=f"over time: {ms:.0f} ms > {TIME_LIMIT_S * 1.5:.1f} s", detail={"ms": ms})
        return Result(True, value=round(cut_weight(n, edges, a), 4), detail={"ms": round(ms, 1), "solution": {"assignment": a}})

    def scene(self, event):
        insts = self.instances(event)
        if not insts:
            return {"type": "skyline"}
        n, edges = make_graph(insts[0])
        return {"type": "graph", "instance": insts[0], "n": n, "edges": edges, "bar": self.bar(event, insts[0])}

    def describe(self):
        return {"time_limit_s": TIME_LIMIT_S, "entry": "python entry.py, JSON on stdin/stdout"}


problem = MaxCut()
