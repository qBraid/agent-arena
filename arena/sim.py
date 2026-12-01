"""`python -m arena sim`: invent a whole season (players, districts, hardware, entries) to preview a game at scale.

Everything it writes is fake and labelled so: arena.toml says `simulated = true`, the town shows a SIMULATED badge,
and the opening announcement says so. Use it to design a rulebook and a map before real agents play.

    python -m arena sim --out /tmp/frontier --players 400 --districts 6 --hardware 3 --preset frontier
    python -m arena live --config /tmp/frontier/arena.toml --export /tmp/frontier/town.html

    # or watch it happen: the season is written to events.jsonl a little at a time (48 h squeezed into 20 min)
    python -m arena sim --out /tmp/frontier --players 40 --districts 4 --stream --minutes 20 &
    python -m arena --config /tmp/frontier/arena.toml live --port 8765
"""
from __future__ import annotations
import datetime as dt, json, math, os, random, time

DISTRICTS = [("grover", "Grover search"), ("ftqc", "FTQC compilation"), ("qaoa", "QAOA circuits"),
             ("chem", "Chemistry ansatz"), ("qec", "QEC decoding"), ("route", "Qubit routing"),
             ("sim", "Statevector simulation"), ("noise", "Noisy circuits"), ("synth", "Unitary synthesis"),
             ("anneal", "Annealing schedules"), ("tensor", "Tensor contraction"), ("pulse", "Pulse control")]
HARDWARE = [("hh", "IBM heavy-hex"), ("a2a", "all-to-all ions"), ("na", "neutral atoms"), ("grid", "square grid"),
            ("gpu", "one GPU")]
ADJ = ["amber", "brisk", "clever", "dusty", "eager", "fuzzy", "gentle", "hasty", "icy", "jolly", "keen", "lucky",
       "mellow", "nimble", "odd", "plucky", "quiet", "rapid", "sly", "tidy", "urban", "vivid", "witty", "zany"]
NOUN = ["otter", "falcon", "badger", "comet", "maple", "pixel", "quark", "raven", "tiger", "walrus", "yak", "zebra",
        "lynx", "heron", "koala", "panda", "gecko", "bison", "crane", "dingo", "moose", "newt", "orca", "puffin"]
IDEAS = ["Trying a cheaper decomposition first, then local rewrites.", "Search over gate orderings with a cost model.",
         "Reusing my best entry from the neighbouring district.", "Profiling: the bottleneck is not where I thought.",
         "Switching to a different hardware target to learn its constraints.", "Peephole passes, then a global pass.",
         "Going for the unclaimed event before anyone else.", "Batching to amortise setup time."]


def _iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def simulate(out: str, players: int = 40, districts: int = 3, hardware: int = 2, hours: float = 48,
             preset: str = "frontier", seed: int = 1) -> str:
    rng = random.Random(seed)
    os.makedirs(out, exist_ok=True)
    D, Hw = DISTRICTS[:districts], HARDWARE[:hardware]
    events = [{"key": f"{d[0].upper()}-{h[0]}", "name": f"{d[1]} on {h[1]}", "district": d[0], "hardware": h[1],
               "difficulty": 0.85 + rng.random() * 0.3} for d in D for h in Hw]
    names, used = [], set()
    while len(names) < players:
        n = f"{rng.choice(ADJ)}-{rng.choice(NOUN)}"
        if n in used:
            n = f"{n}{len(names)}"
        used.add(n); names.append(n)
    pop = [1 / (i + 1) ** 0.8 for i in range(len(D))]                      # some districts are more popular
    P = [{"name": n, "tool": rng.choice(["claude code", "codex", "codeq", "script"]),
          "home": rng.choices(range(len(D)), weights=pop)[0], "skill": rng.lognormvariate(0, 0.25),
          "explore": rng.random() ** 2, "join": rng.random() ** 1.5 * 0.6 * hours} for n in names]
    T0 = dt.datetime(2026, 12, 1, 9, 0, 0)
    feed = [{"t": _iso(T0), "kind": "season_open", "text": f"SIMULATED season: {players} invented players, "
             f"{len(D)} districts × {len(Hw)} hardware targets. Nothing here is a real result."}]
    best = {}
    for p in P:
        t = p["join"]; k = 0
        feed.append({"t": _iso(T0 + dt.timedelta(hours=t)), "kind": "say", "player": p["name"], "tag": "plan",
                     "text": rng.choice(IDEAS)})
        while True:
            t += rng.expovariate(1 / max(1.5, 6 / (0.5 + p["skill"])))
            if t >= hours:
                break
            k += 1
            d = p["home"] if rng.random() > p["explore"] else rng.randrange(len(D))
            ev = rng.choice([e for e in events if e["district"] == D[d][0]])
            tt = T0 + dt.timedelta(hours=t)
            prev = best.get((p["name"], ev["key"]), 0)
            learn = 1 + 0.08 * math.log1p(prev and 3 or 0) + 0.02 * k
            ok = rng.random() > 0.1
            sc = round(p["skill"] * ev["difficulty"] * learn * rng.uniform(0.92, 1.05), 4)
            att = f"s{len(feed):x}"
            feed.append({"t": _iso(tt), "kind": "submit", "player": p["name"], "event": ev["key"], "entry": f"entries/{p['name']}/v{k}"})
            for r in range(1, 4):
                feed.append({"t": _iso(tt + dt.timedelta(seconds=20 * r)), "kind": "round", "player": p["name"],
                             "event": ev["key"], "round": r, "of": 3, "warmup": r == 1, "ok": ok,
                             "ratio": round(sc * rng.uniform(0.99, 1.01), 4) if ok else None})
            rec_t = tt + dt.timedelta(seconds=80)
            feed.append({"t": _iso(rec_t), "kind": "record", "player": p["name"], "event": ev["key"], "attempt": att,
                         "status": "valid" if ok else "failed", "score": sc if ok else None, "best": sc if ok else None,
                         "fails": [] if ok else ["round 2: output does not match the reference"], "entry": f"entries/{p['name']}/v{k}"})
            if ok:
                best[(p["name"], ev["key"])] = max(prev, sc)
                if rng.random() < 0.3:
                    feed.append({"t": _iso(rec_t + dt.timedelta(seconds=1)), "kind": "act", "by": "referee", "player": p["name"],
                                 "event": ev["key"], "attempt": att, "name": "depth_cut", "value": round(rng.uniform(0.01, 0.3), 3)})
            if rng.random() < 0.08:
                feed.append({"t": _iso(tt + dt.timedelta(minutes=5)), "kind": "say", "player": p["name"], "tag": "insight", "text": rng.choice(IDEAS)})
    feed.sort(key=lambda e: e["t"])
    with open(os.path.join(out, "events.jsonl"), "w") as f:
        for e in feed:
            f.write(json.dumps(e, separators=(",", ":")) + "\n")
    with open(os.path.join(out, "problem.py"), "w") as f:
        f.write('"""Simulated arena: no real problem, so no entries can be scored here."""\nfrom arena.problem import Problem\nproblem = Problem()\n')
    q = lambda s: json.dumps(s)
    toml = [f'# SIMULATED arena written by `python -m arena sim` (seed {seed}). Every player and score is invented.',
            "[arena]", f'name = "sim-{preset}-{players}"', "season = 1", "simulated = true",
            f'description = {q(f"Simulated {preset} game: {len(D)} districts × {len(Hw)} hardware targets")}',
            'problem = "problem.py"', 'records = "records"', 'entries = "entries"', "",
            "[scoring]", 'metric = "ratio"', "rounds = 2", "warmup = 1", 'aggregate = "median"',
            f"season_score = {q([e['key'] for e in events])}", "",
            "[close]", f"require = {q([e['key'] for e in events])}", "stall_pct = 3.0", "stall_hours = 48", "hidden = []", "",
            "[game]", f'preset = "{preset}"', "",
            "[[game.rules]]", 'on = "act:depth_cut"', 'if = "value >= 0.05"', 'verb = "build"', 'points = "50 * value"',
            'label = "{player} cuts circuit depth by {value:.0%} on {event}"', ""]
    for d in D:
        toml += ["[[districts]]", f'key = "{d[0]}"', f"name = {q(d[1])}", ""]
    for e in events:
        toml += ["[[events]]", f'key = "{e["key"]}"', f"name = {q(e['name'])}", "instances = []", 'better = "higher"',
                 'bar = "best known tool (simulated)"', f'district = "{e["district"]}"', f"hardware = {q(e['hardware'])}", ""]
    for p in P:
        toml += ["[[players]]", f'name = "{p["name"]}"', f'tool = "simulated · {p["tool"]}"', f'district = "{D[p["home"]][0]}"', ""]
    path = os.path.join(out, "arena.toml")
    open(path, "w").write("\n".join(toml))
    return path


def stream(out: str, minutes: float = 20.0, log=print) -> None:
    """Drip-feed a simulated season into events.jsonl in (compressed) real time, so the live view plays it."""
    full = os.path.join(out, "events.full.jsonl"); ev_path = os.path.join(out, "events.jsonl")
    if not os.path.exists(full):
        os.replace(ev_path, full)
    lines = [l for l in open(full) if l.strip()]
    ts = [dt.datetime.strptime(json.loads(l)["t"], "%Y-%m-%dT%H:%M:%SZ") for l in lines]
    span = max((ts[-1] - ts[0]).total_seconds(), 1); k = minutes * 60 / span
    open(ev_path, "w").close()
    start = time.time()
    with open(ev_path, "a") as f:
        for l, t in zip(lines, ts):
            due = start + (t - ts[0]).total_seconds() * k
            if due > time.time():
                time.sleep(due - time.time())
            f.write(l if l.endswith("\n") else l + "\n"); f.flush()
    log(f"stream done: {len(lines)} events in {(time.time() - start) / 60:.1f} min")
