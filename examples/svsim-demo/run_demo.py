"""Simulator Grand Prix: four scripted bots race to simulate small circuits fastest (no AI agents, no credits).

    python examples/svsim-demo/run_demo.py --fresh                 # about 20 minutes (--speed 2 for ~10)
    python -m arena --config examples/svsim-demo/arena.toml live --port 8765

Each bot behaves like a player: it says its plan, freezes a new entry folder (a numpy simulator built from
problems/svsim/sim_template.py with its own switches), submits it to the real referee, reads its record and reacts.
Some ideas fail on purpose, the way real ones do: complex64 is fast but misses the 1e-8 check, and one refactor
drops the random Z-strings. Real agents play the same game by writing entry.py themselves.
"""
import argparse, json, os, random, shutil, sys, threading, time
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, ROOT)
from arena.core import load_config, tree_fingerprint, PROTOCOL, standings
from arena.transport import LocalTransport, TYPE_SUBMIT, TYPE_STATUS
from arena.referee import Referee
from arena import events as EV

TPL = open(os.path.join(ROOT, "problems", "svsim", "sim_template.py")).read()
ALL = ["F8", "F10", "F12", "Q8", "Q10", "Q12"]
TB, LD, BA, BD, BDZ = ({"mode": "textbook"}, {"mode": "loop", "diag": True}, {"mode": "batch"},
                       {"mode": "batch", "diag": True}, {"mode": "batch", "diag": True, "zcache": True})

PLANS = {   # (think s, say, tag, switches, events)
  "nova": [(5, "Starting from the textbook: tensordot per gate. Correct first, fast later.", "v1", TB, ["F8", "Q8"]),
           (60, "rz and rzz are diagonal. Accumulating their phases and exponentiating once per run of diagonal gates.", "v2", LD, ["F8", "F10", "Q8"]),
           (90, "Profiling says Python overhead per gate dominates. Simulating every parameter set at once: one (B, 2^n) array.", "v3", BD, ["F8", "F10", "F12"]),
           (100, "Same engine everywhere: taking it to the QAOA side.", "v3", BD, ["Q8", "Q10", "Q12"]),
           (120, "Observables: the sign vector of each Z-string is the same every set. Computing them once, int8.", "v4", BDZ, ["F8", "F12", "Q8", "Q12"]),
           (150, "Last pass: resubmitting where the field caught up.", "v4", BDZ, ["F10", "Q10"])],
  "pixel": [(10, "Batching first: all parameter sets in one array. Big wins where the circuit is small.", "v1", BA, ["F8", "Q8"]),
            (70, "Batching alone loses at 12 qubits: every rz pays a full exp. Fusing the diagonal gates.", "v2", BD, ["F8", "F12", "Q8"]),
            (80, "complex64 halves the memory traffic. Trying single precision.", "v3", {**BD, "single": True}, ["F12"]),
            (60, "Single precision misses 1e-8 by a mile. Back to complex128, plus cached Z-string signs.", "v4", BDZ, ["F10", "F12", "Q10"]),
            (140, "Covering the rest of the map.", "v4", BDZ, ["Q12", "F8"])],
  "quill": [(15, "One state at a time, reshaped vectors, no tensordot. Simple loops are easy to get right.", "v1", {"mode": "loop"}, ["Q8", "Q10"]),
            (70, "Fusing diagonal phases into one multiply per layer.", "v2", LD, ["Q8", "Q10", "Q12"]),
            (90, "Refactored the observable code to batch the expectation values.", "v3", {**BD, "skip_random": True}, ["Q12"]),
            (45, "The refactor dropped the random Z-strings. Fixed, and kept the batching.", "v4", BD, ["Q12", "Q10", "F10"]),
            (130, "Trying my engine on the floquet island.", "v4", BD, ["F8", "F12"]),
            (120, "Caching the observable signs too.", "v5", BDZ, ["Q8", "Q12", "F12"])],
  "ember": [(20, "QAOA specialist: batched and diagonal-fused from the start. Claiming the QAOA tiers.", "v1", BD, ["Q8", "Q10", "Q12"]),
            (110, "Cached observable signs: every QAOA edge is a Z-string.", "v2", BDZ, ["Q12", "Q10", "Q8"]),
            (150, "Crossing the causeway: the floquet island next.", "v2", BDZ, ["F10", "F12"]),
            (160, "Defending the QAOA lead.", "v2", BDZ, ["Q12"])],
}


def bot(cfg, qdir, name, plan, speed):
    t = LocalTransport(qdir, name)
    for think, say, tag, params, evs in plan:
        time.sleep(think / speed * random.uniform(.8, 1.2))
        if say:
            EV.emit(cfg, "say", player=name, text=say, tag="strategy" if tag == "v1" else "plan")
        folder = os.path.join(cfg["_root"], "entries", name, tag)
        if not os.path.exists(folder):
            os.makedirs(folder)
            open(os.path.join(folder, "entry.py"), "w").write(TPL.replace("__PARAMS__", json.dumps(params)))
        fp, _ = tree_fingerprint(folder)
        for ev in evs:
            t.send("referee", {"protocol": PROTOCOL, "kind": "submit", "player": name, "event": ev,
                               "entry": os.path.relpath(folder, cfg["_root"]), "fingerprint": fp}, TYPE_SUBMIT)
            t.wait(TYPE_STATUS, timeout_s=900)
            time.sleep(random.uniform(3, 10) / speed)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fresh", action="store_true", help="clear records, entries and events first")
    ap.add_argument("--speed", type=float, default=1.0, help="think faster (2 = about half the wall time)")
    a = ap.parse_args()
    cfg = load_config(os.path.join(HERE, "arena.toml"))
    if a.fresh:
        for d in ("records", "entries", "_queue"):
            shutil.rmtree(os.path.join(cfg["_root"], d), ignore_errors=True)
        for f in ("events.jsonl", "RULINGS.jsonl"):
            p = os.path.join(cfg["_root"], f)
            if os.path.exists(p): os.remove(p)
    qdir = os.path.join(cfg["_root"], "_queue")
    random.seed(5)
    ref = Referee(cfg, LocalTransport(qdir, "referee"), roster={})
    threading.Thread(target=ref.loop, kwargs={"timeout_s": 7200}, daemon=True).start()
    EV.emit(cfg, "announce", text="Lights out! Four simulators, two islands, six circuits from 8 to 12 qubits. "
            "Beat the textbook simulator; every answer is checked to 1e-8.")
    ths = [threading.Thread(target=bot, args=(cfg, qdir, n, p, a.speed)) for n, p in PLANS.items()]
    for th in ths: th.start()
    for th in ths: th.join()
    time.sleep(3)
    st = standings(cfg)
    EV.emit(cfg, "announce", text="Chequered flag. " + " · ".join(f"{k}: {v['player']} {v['score']:.2f}x" for k, v in st["leaders"].items()))
    print(json.dumps({k: (v["player"], round(v["score"], 3)) for k, v in st["leaders"].items()}), "season", st["season_score"])


if __name__ == "__main__":
    main()
