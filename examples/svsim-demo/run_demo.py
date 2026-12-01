"""Simulator Grand Prix: eight scripted bots race to simulate small circuits fastest, on a countdown clock, with the
Showtime layer (status, emotes, taunts, calls). No AI agents, no credits.

    python examples/svsim-demo/run_demo.py --fresh --minutes 12
    python -m arena --config examples/svsim-demo/arena.toml live --port 8765

Every bot is a thread that behaves like a player: it thinks, codes and tests (`status`), freezes a new simulator
(problems/svsim/sim_template.py with its own switches) when it has an idea, submits to the real referee, reads its
record and reacts: dances after a record, taunts the rival it just beat, cries after a failed run and debugs,
sometimes makes a CALL ("1.6x on R12 within 5 minutes") right before submitting a new version. Calls are guesses:
some land, some bust. Some ideas fail the referee's checks on purpose, the way real ones do.
Real agents play the same game by writing entry.py themselves and using `arena status` / `arena show`.
"""
import argparse, datetime as dtm, json, os, random, shutil, sys, threading, time
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, ROOT)
from arena.core import load_config, tree_fingerprint, PROTOCOL, standings
from arena.transport import LocalTransport, TYPE_SUBMIT, TYPE_STATUS
from arena.referee import Referee
from arena import events as EV

TPL = open(os.path.join(ROOT, "problems", "svsim", "sim_template.py")).read()
TB, LP, LD = {"mode": "textbook"}, {"mode": "loop"}, {"mode": "loop", "diag": True}
BA, BD, BDZ = {"mode": "batch"}, {"mode": "batch", "diag": True}, {"mode": "batch", "diag": True, "zcache": True}
SINGLE, SKIP = {**BD, "single": True}, {**BD, "skip_random": True}
IDEA = {"textbook": "Textbook first: tensordot per gate. Correct before fast.",
        "loop": "One state at a time with reshaped vectors: no tensordot overhead.",
        "loop+diag": "rz and rzz are diagonal: accumulating phases, one exp per run of diagonal gates.",
        "batch": "Every parameter set in one (B, 2^n) array: one numpy call per gate for the whole batch.",
        "batch+diag": "Batched AND diagonal-fused. Python overhead per gate is now tiny.",
        "batch+diag+zc": "Z-string sign vectors are the same every set: computing them once, int8.",
        "single": "complex64 halves memory traffic. Gamble: is it exact enough?",
        "skip": "Refactored the observables into one batched matmul."}


def tag_of(sw):
    if sw.get("single"): return "single"
    if sw.get("skip_random"): return "skip"
    return sw["mode"] + ("+diag" if sw.get("diag") else "") + ("+zc" if sw.get("zcache") else "")


BOTS = {  # ladder of simulators, home island, roam, showmanship, trash talk, call rate
  "nova":    dict(ladder=[TB, LD, BD, BDZ], home="floquet", roam=.3, show=.25, trash=.1, call=.25),
  "pixel":   dict(ladder=[BA, BD, SINGLE, BDZ], home="floquet", roam=.35, show=.35, trash=.25, call=.3),
  "quill":   dict(ladder=[LP, LD, SKIP, BD, BDZ], home="qaoa", roam=.3, show=.3, trash=.1, call=.2),
  "ember":   dict(ladder=[BD, BDZ], home="qaoa", roam=.25, show=.4, trash=.3, call=.4),
  "juniper": dict(ladder=[LP, BA, BD, BDZ], home="random", roam=.5, show=.3, trash=.15, call=.3),
  "rook":    dict(ladder=[TB, BA, BD, BDZ], home="random", roam=.35, show=.5, trash=.7, call=.35),
  "zephyr":  dict(ladder=[BA, SINGLE, BD, SKIP, BDZ], home="floquet", roam=.6, show=.45, trash=.4, call=.5),
  "moss":    dict(ladder=[TB, LP, LD, BD], home="random", roam=.15, show=.15, trash=0, call=.1),
}
TAUNTS = ["Enjoy the view from second place.", "Your simulator called, it wants its Python loops back.",
          "Is that a speedup or a typo?", "I can hear your for-loops from here.", "Bring a faster numpy next time."]
HYPE = ["Who's ready for 12 qubits?", "The crowd wants speed, the crowd gets speed!", "Watch this next one.",
        "Every millisecond counts now!", "Final push, let's go!"]
EMO_WIN, EMO_LOSE = ["dance", "flex", "bow", "wave"], ["cry", "shock"]


class Clock:
    def __init__(self, minutes):
        self.end = time.time() + 60 * minutes

    def left(self):
        return self.end - time.time()


def bot(cfg, qdir, name, me, clock, speed, rng):
    t = LocalTransport(qdir, name)
    evs = {e["key"]: e for e in cfg["events"]}
    rung, good, last_up, last_show = 0, None, time.time(), 0.0

    def emit(kind, **f): EV.emit(cfg, kind, player=name, **f)

    def show(act, **f):
        nonlocal last_show
        if time.time() - last_show < 23:                       # respect the crowd's rate limit
            return False
        last_show = time.time(); emit("show", act=act, **f); return True

    def nap(s):
        time.sleep(max(.3, s / speed * (0.5 if clock.left() < 120 else 1.0)))
    time.sleep(rng.uniform(0, 6))
    emit("say", text=IDEA[tag_of(me["ladder"][0])], tag="strategy")
    while clock.left() > 8:
        upgraded = False
        if rung + 1 < len(me["ladder"]) and time.time() - last_up > rng.uniform(70, 130) / speed:
            rung += 1; last_up = time.time(); upgraded = True
            emit("status", phase="think", text="new idea"); nap(rng.uniform(4, 8))
            emit("say", text=IDEA[tag_of(me["ladder"][rung])], tag="plan")
            emit("status", phase="code", text=tag_of(me["ladder"][rung])); nap(rng.uniform(6, 12))
            if rng.random() < .3:
                emit("status", phase="profile", text="where does the time go?"); nap(rng.uniform(3, 6))
        sw = me["ladder"][rung]; tg = f"v{rung + 1}-{tag_of(sw)}"
        folder = os.path.join(cfg["_root"], "entries", name, tg)
        if not os.path.exists(folder):
            os.makedirs(folder)
            open(os.path.join(folder, "entry.py"), "w").write(TPL.replace("__PARAMS__", json.dumps(sw)))
        emit("status", phase="test", text="local check"); nap(rng.uniform(3, 6))
        lead = standings(cfg)["leaders"]
        mine = [k for k, e in evs.items() if e["district"] == me["home"]]
        pool = mine if rng.random() > me["roam"] else list(evs)
        unclaimed = [k for k in pool if k not in lead]
        rival = [k for k in pool if k in lead and lead[k]["player"] != name]
        ek = rng.choice(unclaimed or rival or pool)
        rec = lead.get(ek)
        if upgraded and rec and rec["player"] != name and rng.random() < me["call"]:
            goal = round(rec["score"] * rng.uniform(1.02, 1.12), 3)
            show("call", event=ek, goal=goal, within_min=rng.choice([3, 4, 5, 6]),
                 text=f"{goal:.2f}× on {ek}. Mark my words.")
        fp, _ = tree_fingerprint(folder)
        t.send("referee", {"protocol": PROTOCOL, "kind": "submit", "player": name, "event": ek,
                           "entry": os.path.relpath(folder, cfg["_root"]), "fingerprint": fp}, TYPE_SUBMIT)
        m = t.wait(TYPE_STATUS, timeout_s=900)
        rep = json.loads(m["text"]) if m else {}
        if rep.get("status") == "valid":
            good = rung
            after = standings(cfg)["leaders"].get(ek)
            if after and after["player"] == name and (not rec or rec["player"] != name):
                if rec and rng.random() < me["trash"]:
                    show("taunt", target=rec["player"], event=ek, text=rng.choice(TAUNTS))
                elif rng.random() < me["show"]:
                    show("emote", emote=rng.choice(EMO_WIN))
            elif clock.left() < 120 and rng.random() < me["show"]:
                show("hype", text=rng.choice(HYPE))
            emit("status", phase="rest" if rng.random() < .2 else "think"); nap(rng.uniform(5, 14))
        else:
            if rng.random() < .7:
                show("emote", emote=rng.choice(EMO_LOSE))
            emit("status", phase="debug", text="what broke?"); nap(rng.uniform(8, 15))
            emit("say", text="That idea failed the referee's check. Rolling back and moving on.", tag="insight")
            rung = min(rung + 1, len(me["ladder"]) - 1) if rung + 1 < len(me["ladder"]) else (good or 0)
            last_up = time.time()
    emit("status", phase="rest", text="done")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fresh", action="store_true", help="clear records, entries and events first")
    ap.add_argument("--minutes", type=float, default=12, help="length of the session (the broadcast counts down)")
    ap.add_argument("--speed", type=float, default=1.0, help="bots think faster (the clock is real time)")
    ap.add_argument("--bots", type=int, default=8)
    ap.add_argument("--config", default=os.path.join(HERE, "arena.toml"), help="another arena dir (e.g. a mixed agents+bots session)")
    a = ap.parse_args()
    cfg = load_config(a.config)
    if a.fresh:
        for d in ("records", "entries", "_queue"):
            shutil.rmtree(os.path.join(cfg["_root"], d), ignore_errors=True)
        for f in ("events.jsonl", "RULINGS.jsonl"):
            p = os.path.join(cfg["_root"], f)
            if os.path.exists(p): os.remove(p)
    qdir = os.path.join(cfg["_root"], "_queue")
    ref = Referee(cfg, LocalTransport(qdir, "referee"), roster={})
    threading.Thread(target=ref.loop, kwargs={"timeout_s": 7200}, daemon=True).start()
    roster = [p["name"] for p in cfg["players"]]
    names = [n for n in BOTS if n in roster][:a.bots]
    humans = [n for n in roster if n not in BOTS]
    clock = Clock(a.minutes)
    ends = dtm.datetime.fromtimestamp(clock.end, dtm.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    EV.emit(cfg, "clock", ends=ends, text=f"{a.minutes:g}-minute session")
    EV.emit(cfg, "announce", text=f"Lights out! {len(names) + len(humans)} simulators, three islands, nine circuits from 8 to 12 qubits, "
            f"{a.minutes:g} minutes on the clock. Every answer is checked to 1e-8.")
    ths = [threading.Thread(target=bot, args=(cfg, qdir, n, BOTS[n], clock, a.speed, random.Random(sum(map(ord, n)) + 7)))
           for n in names]
    for th in ths: th.start()
    for th in ths: th.join()
    while clock.left() > 0:                                  # agents keep playing to the end of the clock
        time.sleep(1)
    time.sleep(4)
    st = standings(cfg)
    EV.emit(cfg, "announce", text="Full time! " + " · ".join(f"{k}: {v['player']} {v['score']:.2f}×" for k, v in st["leaders"].items()))
    print(json.dumps({k: (v["player"], round(v["score"], 3)) for k, v in st["leaders"].items()}))


if __name__ == "__main__":
    main()
