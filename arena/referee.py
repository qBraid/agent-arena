"""The referee: claims submissions from its inbox, scores frozen entries, writes records, replies.

It is a deterministic script on purpose. It is not an agent, so mail cannot talk it into anything, and it is
cheap to leave running on the scoring machine:

    python -m arena referee --config arena.toml            # loop forever (Ctrl-C to stop)
    python -m arena referee --config arena.toml --once     # handle one submission, then exit
"""
from __future__ import annotations
import json, os, secrets, statistics, time, collections
from .core import load_config, tree_fingerprint, ratio, geomean, write_record, utcnow, PROTOCOL
from .problem import load_problem
from .transport import TYPE_SUBMIT, TYPE_STATUS, parse_payload
from . import events as EV


class Referee:
    def __init__(self, cfg: dict, transport, roster: dict | None = None, log=print):
        self.cfg, self.t, self.log = cfg, transport, log
        self.problem = load_problem(os.path.join(cfg["_root"], cfg["arena"]["problem"]))
        self.events = {e["key"]: e for e in cfg["events"]}
        self.players = {p["name"]: p for p in cfg["players"]}
        self.roster = roster if roster is not None else load_roster(cfg)   # sender agent id -> player name
        os.makedirs(os.path.join(cfg["_root"], cfg["arena"].get("records", "records")), exist_ok=True)
        self.frozen_path = os.path.join(cfg["_root"], cfg["arena"].get("records", "records"), "frozen.json")
        self.frozen = json.load(open(self.frozen_path)) if os.path.exists(self.frozen_path) else {}
        self.recent = collections.defaultdict(list)

    # ---- one submission -------------------------------------------------------------------------------
    def handle(self, msg: dict) -> dict:
        p = parse_payload(msg)
        if not p or p.get("kind") != "submit":
            return self._reject(msg, None, "not an arena submission (expected a JSON payload with protocol and kind)")
        player = self.roster.get(msg["from"]) or (msg["from"] if msg["from"] in self.players else None)
        if not player:
            return self._reject(msg, None, f"sender {msg['from']} is not a registered player")
        if p.get("player") not in (None, player):
            return self._reject(msg, player, "payload names a different player than the sender")
        ev = self.events.get(p.get("event"))
        if not ev or p["event"] in self.cfg["close"].get("hidden", []):
            return self._reject(msg, player, f"unknown or hidden event {p.get('event')}")
        root = os.path.realpath(os.path.join(self.cfg["_root"], self.cfg["arena"].get("entries", "entries"), player))
        entry = os.path.realpath(os.path.join(self.cfg["_root"], p.get("entry", "")))
        if not entry.startswith(root + os.sep) or not os.path.isdir(entry):
            return self._reject(msg, player, f"entry must be a folder under entries/{player}/")
        fp, nfiles = tree_fingerprint(entry)
        if p.get("fingerprint") and p["fingerprint"] != fp:
            return self._reject(msg, player, "fingerprint mismatch: the folder changed after you froze it")
        rel = os.path.relpath(entry, self.cfg["_root"])
        if rel in self.frozen and self.frozen[rel] != fp:
            return self._reject(msg, player, f"{rel} was edited after its first submission; freeze a new folder")
        if not self._rate_ok(player):
            return self._reject(msg, player, "rate limit: too many attempts this hour")
        self.frozen[rel] = fp
        json.dump(self.frozen, open(self.frozen_path, "w"), indent=1)
        EV.emit(self.cfg, "submit", player=player, event=ev["key"], entry=rel)
        rec = self.score(player, ev, entry, rel, fp, nfiles)
        rec["request"] = msg["id"]
        path = write_record(self.cfg, rec)
        self._notify(msg, rec, path)
        return rec

    def score(self, player, ev, entry, rel, fp, nfiles, instances=None) -> dict:
        sc = self.cfg["scoring"]
        insts = instances or self.problem.instances(ev)
        rounds, fails = [], []
        nr = sc.get("warmup", 1) + sc.get("rounds", 5)
        best_sol = (None, None)                       # (ratio, solution) of the best timed round, first instance
        acts = {}                                     # domain actions the problem reports (Result.detail["acts"]), by name
        for r in range(nr):
            seed = secrets.randbits(31)
            per = []
            for inst in insts:
                res = self.problem.evaluate(entry, ev, inst, seed, timeout_s=600)
                bar = self.problem.bar(ev, inst)
                sol = res.detail.pop("solution", None) if isinstance(res.detail, dict) else None
                for act in (res.detail.pop("acts", None) or []) if isinstance(res.detail, dict) and res.ok else []:
                    if isinstance(act, dict) and act.get("name") and r >= sc.get("warmup", 1):
                        acts[act["name"]] = act if acts.get(act["name"]) is None or (act.get("value") or 0) > (acts[act["name"]].get("value") or 0) else acts[act["name"]]
                per.append({"instance": inst, "ok": res.ok, "value": res.value, "bar": bar, "why": res.why,
                            "ratio": ratio(res.value, bar, ev["better"]) if res.ok else None, **res.detail})
                if not res.ok:
                    fails.append(f"round {r} {inst}: {res.why}")
                if sol is not None and inst == insts[0] and r >= sc.get("warmup", 1) and res.ok:
                    rr = ratio(res.value, bar, ev["better"])
                    if best_sol[0] is None or rr > best_sol[0]:
                        best_sol = (rr, {"instance": inst, "data": sol})
            rounds.append({"seed": seed, "warmup": r < sc.get("warmup", 1), "instances": per,
                           "ratio": geomean([x["ratio"] for x in per]) if all(x["ok"] for x in per) else None})
            if not instances:
                EV.emit(self.cfg, "round", player=player, event=ev["key"], round=r + 1, of=nr,
                        warmup=r < sc.get("warmup", 1), ok=all(x["ok"] for x in per), ratio=rounds[-1]["ratio"])
        timed = [x["ratio"] for x in rounds if not x["warmup"]]
        ok = not fails and all(v is not None for v in timed)
        agg = sc.get("aggregate", "median")
        score = (statistics.median(timed) if agg == "median" else max(timed)) if ok else None
        return {"protocol": PROTOCOL, "arena": self.cfg["arena"]["name"], "season": self.cfg["arena"].get("season", 1),
                "attempt": f"{int(time.time() * 1000):x}", "time": utcnow(), "player": player, "event": ev["key"],
                "entry": rel, "fingerprint": fp, "files": nfiles, "status": "valid" if ok else "failed",
                "score": round(score, 6) if score is not None else None, "aggregate": agg,
                "score_best": round(max(timed), 6) if ok else None, "bar": ev.get("bar", ""), "better": ev["better"],
                "fails": fails[:10], "rounds": rounds, "problem": self.problem.describe(), "solution": best_sol[1],
                "acts": list(acts.values()) if not fails else []}

    # ---- helpers --------------------------------------------------------------------------------------
    def _rate_ok(self, player):
        lim = self.cfg.get("budget", {}).get("max_attempts_per_player_per_hour", 6)
        now = time.time()
        self.recent[player] = [t for t in self.recent[player] if now - t < 3600]
        if len(self.recent[player]) >= lim:
            return False
        self.recent[player].append(now)
        return True

    def _reject(self, msg, player, why):
        self.log(f"[referee] REJECT {msg.get('from')}: {why}")
        EV.emit(self.cfg, "rejected", player=player, why=why)
        try:
            self.t.send(msg["from"], {"protocol": PROTOCOL, "kind": "rejected", "why": why}, TYPE_STATUS,
                        reply_to=msg["id"])
        except Exception as e:
            self.log(f"[referee] could not reply: {e}")
        return {"status": "rejected", "why": why, "player": player}

    def _notify(self, msg, rec, path):
        summary = {"protocol": PROTOCOL, "kind": "record", "attempt": rec["attempt"], "player": rec["player"],
                   "event": rec["event"], "status": rec["status"], "score": rec["score"],
                   "record": os.path.relpath(path, self.cfg["_root"]), "fails": rec["fails"][:3]}
        self.log(f"[referee] {rec['player']} {rec['event']} {rec['status']} score={rec['score']} -> {summary['record']}")
        EV.emit(self.cfg, "record", player=rec["player"], event=rec["event"], attempt=rec["attempt"], status=rec["status"],
                score=rec["score"], best=rec["score_best"], fails=rec["fails"][:2], solution=rec.get("solution"), entry=rec["entry"])
        for act in rec.get("acts", []) if rec["status"] == "valid" else []:      # verified domain actions, for the game layer
            EV.emit(self.cfg, "act", by="referee", player=rec["player"], event=rec["event"], attempt=rec["attempt"],
                    **{k: v for k, v in act.items() if k not in ("kind", "t", "by", "player", "event", "attempt")})
        self.t.send(msg["from"], summary, TYPE_STATUS, reply_to=msg["id"])
        coord = self.cfg.get("roles", {}).get("coordinator_id")
        if coord:
            self.t.send(coord, summary, TYPE_STATUS)

    def loop(self, once=False, timeout_s=600):
        while True:
            msg = self.t.wait(TYPE_SUBMIT, timeout_s=timeout_s)
            if msg:
                try:
                    self.handle(msg)
                except Exception as e:                      # never die on one bad entry
                    self._reject(msg, None, f"referee error: {type(e).__name__}: {e}")
            if once:
                return


def load_roster(cfg) -> dict:
    p = os.path.join(cfg["_root"], "roster.json")
    if not os.path.exists(p):
        return {}
    j = json.load(open(p))
    return {a: name for name, ids in j.get("players", {}).items() for a in ids}
