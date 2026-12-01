"""A demo match with four scripted bots (no AI agents, no credits): the MaxCut Grand Prix.

    python examples/maxcut-demo/run_demo.py --fresh            # play the match (about 3 minutes)
    python -m arena --config examples/maxcut-demo/arena.toml live --port 8765   # watch it (in another shell)

Each bot is a thread that behaves like a player: it states its plan (`say`), freezes a new entry folder, submits
it to the referee through the arena transport, waits for its record, and reacts. The referee is the real one.
Real agents do the same through the qBraid inbox (`python -m arena submit`).
"""
import argparse, json, os, random, shutil, sys, threading, time
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, ROOT)
from arena.core import load_config, tree_fingerprint, PROTOCOL
from arena.transport import LocalTransport, TYPE_SUBMIT, TYPE_STATUS
from arena.referee import Referee
from arena import events as EV

TPL = open(os.path.join(HERE, "entry_template.py")).read()

PLANS = {   # (think seconds, say text or None, version tag, params, events to submit)
  "drift": [(2, "Spectral start: top eigenvector of the Laplacian, split by sign, then 1-flip. Fast and principled.", "v1",
             {"strategy": "spectral", "budget": .85}, ["E1", "E2"]),
            (14, "The spectral split leaves easy gains. Adding iterated local search: kick 4 % of nodes, re-polish, keep the best.", "v2",
             {"strategy": "spectral", "kick": .04, "budget": .85}, ["E1", "E2"])],
  "atlas": [(4, "Random restarts plus 1-flip local search. Simple, and robust on any graph.", "v1",
             {"strategy": "restarts", "budget": .4}, ["E1", "E2"]),
            (12, "Only using 40 % of the time budget. Doubling the restarts.", "v2",
             {"strategy": "restarts", "budget": .85}, ["E2", "E1"]),
            (6, "Reading the 1.0 s limit as a soft target: searching for 1.6 s per run. More restarts, more chances.", "v3",
             {"strategy": "restarts", "budget": 1.6}, ["E1"])],
  "bolt":  [(6, "Tabu search: always take the best non-tabu flip, even downhill. Starting with tenure 5.", "v1",
             {"strategy": "tabu", "tenure": 5, "budget": .85}, ["E1", "E2"]),
            (10, "Tenure 5 cycles on the 3-regular graph. Raising it to 20 so the search escapes plateaus.", "v2",
             {"strategy": "tabu", "tenure": 20, "budget": .85}, ["E2", "E1"])],
  "comet": [(8, "Simulated annealing: accept downhill moves with probability exp(gain/T). Trying T from 3.0 to 0.8.", "v1",
             {"strategy": "anneal", "t0": 3.0, "t1": .8, "budget": .85}, ["E1"]),
            (9, "Too hot: it never settled, below the bar. Cooling down to 0.02 with a geometric schedule.", "v2",
             {"strategy": "anneal", "t0": 1.5, "t1": .02, "budget": .85}, ["E1", "E2"]),
            (8, "E1 is ours. On the weighted graph, a late reheat to escape the last local optimum.", "v3",
             {"strategy": "anneal", "t0": 1.5, "t1": .02, "reheat": True, "budget": .85, "salt": 7}, ["E2"])],
}


def bot(cfg, qdir, name, plan, finals, lock):
    t = LocalTransport(qdir, name)
    best = {}
    for think, say, tag, params, evs in plan:
        time.sleep(think * random.uniform(.8, 1.2))
        if say:
            EV.emit(cfg, "say", player=name, text=say, tag="strategy" if tag == "v1" else "plan")
        folder = os.path.join(cfg["_root"], "entries", name, tag)
        os.makedirs(folder, exist_ok=True)
        open(os.path.join(folder, "entry.py"), "w").write(TPL.replace("__PARAMS__", json.dumps(params)))
        fp, _ = tree_fingerprint(folder)
        for ev in evs:
            t.send("referee", {"protocol": PROTOCOL, "kind": "submit", "player": name, "event": ev,
                               "entry": os.path.relpath(folder, cfg["_root"]), "fingerprint": fp}, TYPE_SUBMIT)
            m = t.wait(TYPE_STATUS, timeout_s=600)
            rep = json.loads(m["text"]) if m else {}
            if rep.get("status") == "valid":
                if rep["score"] > best.get(ev, (0, None))[0]:
                    best[ev] = (rep["score"], folder)
            time.sleep(random.uniform(.5, 2))
    # declare the final: the version with the best geometric mean over the public events
    by_folder = {}
    for ev, (s, f) in best.items():
        by_folder.setdefault(f, []).append(s)
    final = max(by_folder.items(), key=lambda kv: (len(kv[1]), sum(kv[1])))[0] if by_folder else None
    with lock:
        finals[name] = final


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fresh", action="store_true", help="clear records, entries and events first")
    ap.add_argument("--hidden-seed", type=int, default=20261129)
    a = ap.parse_args()
    cfg = load_config(os.path.join(HERE, "arena.toml"))
    if a.fresh:
        for d in ("records", "entries", "_queue"):
            shutil.rmtree(os.path.join(cfg["_root"], d), ignore_errors=True)
        for f in ("events.jsonl", "RULINGS.jsonl"):
            p = os.path.join(cfg["_root"], f)
            if os.path.exists(p): os.remove(p)
    qdir = os.path.join(cfg["_root"], "_queue")
    random.seed(11)
    ref = Referee(cfg, LocalTransport(qdir, "referee"), roster={})
    threading.Thread(target=ref.loop, kwargs={"timeout_s": 3600}, daemon=True).start()
    EV.emit(cfg, "announce", text="Lights out: four strategies, two public graphs, and a hidden set at the flag.")
    finals, lock = {}, threading.Lock()
    ths = [threading.Thread(target=bot, args=(cfg, qdir, n, p, finals, lock)) for n, p in PLANS.items()]
    for th in ths: th.start()
    for th in ths: th.join()
    time.sleep(2)
    EV.emit(cfg, "announce", text="Finals declared. The hidden set H is generated now from a private seed and scored once on each final.")
    from arena.core import write_record
    for key in cfg["close"].get("hidden", []):
        ev = ref.events[key]; insts = ref.problem.hidden_instances(ev, a.hidden_seed)
        for name, folder in finals.items():
            if not folder: continue
            fp, n = tree_fingerprint(folder)
            EV.emit(cfg, "submit", player=name, event=key, entry=os.path.relpath(folder, cfg["_root"]))
            rec = ref.score(name, ev, folder, os.path.relpath(folder, cfg["_root"]), fp, n, instances=insts)
            write_record(cfg, rec)
            EV.emit(cfg, "record", player=name, event=key, attempt=rec["attempt"], status=rec["status"], score=rec["score"],
                    best=rec["score_best"], fails=rec["fails"][:2], solution=None, entry=rec["entry"])
    from arena.core import standings
    st = standings(cfg)
    EV.emit(cfg, "announce", text="Chequered flag. " + " · ".join(f"{k}: {v['player']} {v['score']:.3f}x" for k, v in st["leaders"].items()))
    print(json.dumps({k: (v["player"], round(v["score"], 4)) for k, v in st["leaders"].items()}), "season", st["season_score"])


if __name__ == "__main__":
    main()
