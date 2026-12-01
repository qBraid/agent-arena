"""The problem interface: the only code you write to host an arena on your own problem.

A problem says, for each event and instance, how to run an entry and what it scored. The referee does
everything else: fresh seeds per round, gating, aggregation, ratios against the frozen bar, records,
fingerprints, standings, replay.

Minimal example (see problems/maxcut/problem.py for a complete one):

    from arena.problem import Problem, Result

    class MyProblem(Problem):
        def instances(self, event):            # names of the instances in an event
            return event["instances"]
        def bar(self, event, instance):        # frozen opponent value for this instance
            return self.bar_table[instance]
        def evaluate(self, entry_dir, event, instance, seed, timeout_s):
            ...                                # run the entry (subprocess!), check it, return a Result
            return Result(ok=True, value=123.4, detail={"ms": 87.0})

    problem = MyProblem()

Rules the referee relies on:
* evaluate() must run the entry in a SEPARATE PROCESS with a timeout (use `run_entry` below). Entry code is
  untrusted: never import it into the referee process.
* evaluate() must CHECK the answer (a correctness gate), not just time it. `ok=False` with a reason when it fails.
* `seed` is fresh per round. Anything the entry could precompute from the instance alone is fair; anything it
  could precompute from the round's random inputs is not, so derive those inputs from `seed`.
* Hidden instances: return them from hidden_instances(seed) at close; never ship them in the repo.
"""
from __future__ import annotations
import dataclasses, json, os, subprocess, sys, time, resource


@dataclasses.dataclass
class Result:
    ok: bool
    value: float | None = None          # the number that is ranked (e.g. cut weight, or ms)
    why: str = ""                       # failure reason when ok is False
    detail: dict = dataclasses.field(default_factory=dict)   # anything else worth recording


class Problem:
    """Subclass and override. Defaults read instances from the event definition."""
    def instances(self, event: dict) -> list[str]:
        return list(event.get("instances", []))

    def hidden_instances(self, event: dict, seed: int) -> list[str]:
        return []

    def bar(self, event: dict, instance: str) -> float:
        raise NotImplementedError

    def evaluate(self, entry_dir: str, event: dict, instance: str, seed: int, timeout_s: float) -> Result:
        raise NotImplementedError

    def describe(self) -> dict:
        return {}

    def scene(self, event: dict) -> dict | None:
        """Optional: what the live view draws on the field for this event. Built-in renderers:
          {"type": "graph", "instance": name, "n": N, "edges": [[i, j, w], ...]}   solutions = {"assignment": [0/1...]}
          {"type": "skyline"}                                                       default: one tower per event
        Put a per-round solution in Result.detail["solution"]; the referee keeps the best round's for the view."""
        return None


def run_entry(cmd: list[str], stdin: str, timeout_s: float, cwd: str, mem_mb: int = 4096) -> tuple[int, str, str, float]:
    """Run untrusted entry code in a child process with a wall-clock timeout and a memory cap.
    Returns (returncode, stdout, stderr, wall_ms). returncode -9 means it was killed on timeout."""
    def limits():
        try:
            resource.setrlimit(resource.RLIMIT_AS, (mem_mb << 20, mem_mb << 20))
        except (ValueError, OSError):
            pass
        os.setsid()
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": cwd, "PYTHONHASHSEED": "0",
           "PYTHONDONTWRITEBYTECODE": "1", "LANG": "C.UTF-8"}   # no tokens, no vault variables
    t0 = time.perf_counter()
    try:
        p = subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=timeout_s, cwd=cwd,
                           env=env, preexec_fn=limits)
        return p.returncode, p.stdout, p.stderr, (time.perf_counter() - t0) * 1e3
    except subprocess.TimeoutExpired as e:
        return -9, e.stdout or "", (e.stderr or "") + "\n[timeout]", (time.perf_counter() - t0) * 1e3


def load_problem(path: str) -> Problem:
    import importlib.util
    spec = importlib.util.spec_from_file_location("arena_problem", path)
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, os.path.dirname(os.path.abspath(path)))
    spec.loader.exec_module(mod)
    return mod.problem
