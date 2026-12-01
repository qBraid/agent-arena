"""The game layer: a rulebook turns the match feed (events.jsonl) into game actions with points.

The science is untouched. Records, the bar, the correctness gate and the pre-registered season score stay
exactly as the referee wrote them. A rulebook only decides two things on top of those verified facts:

  1. what each fact LOOKS like in Agent Town (a verb the town can animate: build, plant_flag, capture, ...), and
  2. how a points race is scored, and who wins it (the goal).

So a host can architect a game ("reward exploring new problems", "reward generality across hardware",
"king of the hill") without touching how entries are judged.

    [game]
    preset = "frontier"                  # start from a preset (classic, grand-prix, frontier, science) ...
    goal   = "most_points"               # ... and override anything: most_points | first_to | season_score
    target = 1000                        # for first_to
    hold_points_per_hour = 5             # optional: points for every hour you hold an event record

    [[game.rules]]                       # rules ADD to the preset's (set replace_rules = true to start empty)
    on     = "act:tcount_drop"           # a fact (trigger); act:<name> = an action your problem reports
    if     = "value >= 0.05"             # optional condition over the fact's fields
    verb   = "build"                     # what the town shows
    points = "100 * value"               # number or formula
    label  = "{player} cuts the T-count by {value:.0%} on {event}"
    cap    = 20                          # optional: at most this many payouts per player (per = "player_event" for per event)

Facts come only from the referee's events (verified) unless a rule says `trust = "player"`. `say` lines are
player-written and earn nothing by default. Points earned from an attempt that a ruling later invalidates are
clawed back (`clawback = true`, the default).
"""
from __future__ import annotations
import ast, math, operator, tomllib

# ------------------------------------------------------------------------------------------------ vocabulary
TRIGGERS = {
    "join":           "first appears in the arena",
    "submit":         "sends an entry to the referee",
    "round_ok":       "a timed round passes the gate",
    "round_fail":     "a timed round fails the gate",
    "valid":          "any valid scored entry",
    "fail":           "an entry fails the correctness gate or the clock",
    "personal_best":  "beats their own best on an event (gain = new / old)",
    "beats_bar":      "goes above the bar (1.0×) on an event for the first time",
    "first_on_event": "posts the first valid result anyone has on an event",
    "event_record":   "sets or improves the event record",
    "overtake":       "takes an event record from another player (target = the previous holder)",
    "new_district":   "posts a first valid result in a district (problem) they had not played",
    "generalist":     "now holds valid results in N districts (field: districts)",
    "milestone":      "crosses one of the score thresholds in `milestones`",
    "revoked":        "a ruling invalidates one of their records",
    "say":            "posts a strategy note (player-written, unverified)",
    "act:<name>":     "your problem reports a domain action through the referee (Result.detail['acts'])",
}
VERBS = {
    "arrive":     ("🚶", "walks into town and sets up camp"),
    "mine":       ("⛏", "hauls a crate to the referee (effort)"),
    "build":      ("🧱", "adds a block to their pile at the Wonder"),
    "plant_flag": ("🚩", "plants their flag on the event's tier"),
    "capture":    ("⚔", "takes the tier's flag from the previous holder"),
    "scout":      ("🧭", "travels to a district and raises a marker there"),
    "bridge":     ("🌉", "builds a road in their colour between two districts"),
    "gift":       ("🎁", "carries a crate to another player's camp"),
    "celebrate":  ("🎉", "throws confetti"),
    "stumble":    ("💥", "trips: smoke at the tower, a sad walk home"),
    "rubble":     ("🏚", "their flag comes down"),
    "speak":      ("💬", "a speech bubble"),
    "none":       ("·", "nothing visible; points only"),
}
GOALS = {
    "most_points":  "most points when the season closes",
    "first_to":     "first player to reach the target",
    "season_score": "the science decides: event records and the pre-registered season score; points are for fun",
}

# ------------------------------------------------------------------------------------------------ presets
PRESETS = {
"classic": """
goal = "season_score"
[[rules]]
on = "join"
verb = "arrive"
points = 0
[[rules]]
on = "personal_best"
verb = "build"
points = "5 + 50 * log2(gain)"
label = "{player} improves on {event}"
[[rules]]
on = "event_record"
verb = "plant_flag"
points = 25
label = "{player} sets the {event} record"
[[rules]]
on = "overtake"
verb = "capture"
points = 15
label = "{player} takes {event} from {target}"
[[rules]]
on = "fail"
verb = "stumble"
points = 0
[[rules]]
on = "say"
verb = "speak"
points = 0
trust = "player"
""",
"grand-prix": """
goal = "most_points"
milestones = [1.05, 1.1, 1.25, 1.5, 2.0]
[[rules]]
on = "join"
verb = "arrive"
points = 0
[[rules]]
on = "submit"
verb = "mine"
points = 1
cap = 40
label = "{player} hauls an entry to the referee"
[[rules]]
on = "personal_best"
verb = "build"
points = "10 + 100 * log2(gain)"
label = "{player} improves on {event} (×{gain:.3f})"
[[rules]]
on = "beats_bar"
verb = "celebrate"
points = 25
label = "{player} beats the bar on {event}"
[[rules]]
on = "first_on_event"
verb = "scout"
points = 30
label = "{player} is first on {event}"
[[rules]]
on = "event_record"
verb = "plant_flag"
points = 50
label = "{player} sets the {event} record"
[[rules]]
on = "overtake"
verb = "capture"
points = 40
label = "{player} takes {event} from {target}"
[[rules]]
on = "milestone"
verb = "celebrate"
points = "20 * milestone"
label = "{player} passes {milestone}× on {event}"
[[rules]]
on = "fail"
verb = "stumble"
points = -2
cap = 25
label = "{player}'s {event} entry fails"
[[rules]]
on = "revoked"
verb = "rubble"
points = 0
label = "a ruling takes back {player}'s {event} result"
[[rules]]
on = "say"
verb = "speak"
points = 0
trust = "player"
""",
"frontier": """
# Open world: many problems (districts) x many hardware targets. Rewards spreading out, discovering
# unclaimed events and generality; a crowded event pays less, so players fan out across the map.
goal = "most_points"
hold_points_per_hour = 2
milestones = [1.1, 1.5, 2.0, 5.0]
[[rules]]
on = "join"
verb = "arrive"
points = 0
[[rules]]
on = "submit"
verb = "mine"
points = 0
[[rules]]
on = "first_on_event"
verb = "scout"
points = 80
label = "{player} discovers {event}"
[[rules]]
on = "new_district"
verb = "scout"
points = 30
label = "{player} enters the {district} district"
[[rules]]
on = "generalist"
verb = "bridge"
points = "25 * districts"
label = "{player} now plays {districts} districts"
[[rules]]
on = "personal_best"
verb = "build"
points = "(5 + 60 * log2(gain)) / sqrt(crowd)"
label = "{player} improves on {event}"
cap = 30
per = "player_event"
[[rules]]
on = "beats_bar"
verb = "celebrate"
points = "40 / sqrt(crowd)"
label = "{player} beats the bar on {event}"
[[rules]]
on = "event_record"
verb = "plant_flag"
points = "60 / sqrt(crowd)"
label = "{player} holds the {event} record"
[[rules]]
on = "overtake"
verb = "capture"
points = 30
label = "{player} takes {event} from {target}"
[[rules]]
on = "fail"
verb = "stumble"
points = 0
[[rules]]
on = "revoked"
verb = "rubble"
points = 0
[[rules]]
on = "say"
verb = "speak"
points = 0
trust = "player"
""",
"science": """
goal = "season_score"
[[rules]]
on = "event_record"
verb = "plant_flag"
points = 1
label = "{player} sets the {event} record"
[[rules]]
on = "overtake"
verb = "capture"
points = 0
[[rules]]
on = "personal_best"
verb = "build"
points = 0
[[rules]]
on = "fail"
verb = "stumble"
points = 0
[[rules]]
on = "say"
verb = "speak"
points = 0
trust = "player"
""",
}

# ------------------------------------------------------------------------------------------------ safe formulas
_FUN = {"log2": lambda x: math.log2(x) if x > 0 else 0.0, "log": lambda x: math.log(x) if x > 0 else 0.0,
        "sqrt": lambda x: math.sqrt(max(x, 0)), "min": min, "max": max, "abs": abs, "round": round}
_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod}
_CMP = {ast.Gt: operator.gt, ast.GtE: operator.ge, ast.Lt: operator.lt, ast.LtE: operator.le,
        ast.Eq: operator.eq, ast.NotEq: operator.ne}


def _check(expr: str) -> ast.AST:
    """Parse a rule formula; only numbers, strings, field names, arithmetic, comparisons, and/or/not and a few functions."""
    tree = ast.parse(str(expr), mode="eval")
    for n in ast.walk(tree):
        ok = isinstance(n, (ast.Expression, ast.Constant, ast.Name, ast.Load, ast.BinOp, ast.UnaryOp, ast.USub,
                            ast.UAdd, ast.Not, ast.BoolOp, ast.And, ast.Or, ast.Compare, ast.Call, ast.IfExp,
                            *_BIN, *_CMP))
        if isinstance(n, ast.Call) and not (isinstance(n.func, ast.Name) and n.func.id in _FUN):
            ok = False
        if not ok:
            raise ValueError(f"not allowed in a rule formula: {type(n).__name__} in {expr!r}")
    return tree


def _eval(node, ctx):
    if isinstance(node, ast.Expression):
        return _eval(node.body, ctx)
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id in _FUN:
            return _FUN[node.id]
        v = ctx.get(node.id)
        return 0 if v is None else v
    if isinstance(node, ast.BinOp):
        a, b = _eval(node.left, ctx), _eval(node.right, ctx)
        if isinstance(node.op, ast.Div) and b == 0:
            return 0.0
        return _BIN[type(node.op)](a, b)
    if isinstance(node, ast.UnaryOp):
        v = _eval(node.operand, ctx)
        return (not v) if isinstance(node.op, ast.Not) else (-v if isinstance(node.op, ast.USub) else v)
    if isinstance(node, ast.BoolOp):
        vals = (_eval(v, ctx) for v in node.values)
        return all(vals) if isinstance(node.op, ast.And) else any(vals)
    if isinstance(node, ast.Compare):
        left = _eval(node.left, ctx)
        for op, c in zip(node.ops, node.comparators):
            right = _eval(c, ctx)
            if not _CMP[type(op)](left, right):
                return False
            left = right
        return True
    if isinstance(node, ast.IfExp):
        return _eval(node.body, ctx) if _eval(node.test, ctx) else _eval(node.orelse, ctx)
    if isinstance(node, ast.Call):
        return _eval(node.func, ctx)(*[_eval(a, ctx) for a in node.args])
    raise ValueError(type(node).__name__)


class _Fmt(dict):
    def __missing__(self, k):
        return "?"


def _label(tpl: str, ctx: dict) -> str:
    try:
        return tpl.format_map(_Fmt({k: v for k, v in ctx.items() if v is not None}))
    except (ValueError, TypeError, KeyError, IndexError):
        return tpl


# ------------------------------------------------------------------------------------------------ rulebook
def rulebook(cfg: dict) -> dict:
    """The effective rulebook: a preset merged with the arena's [game] section. Raises ValueError if invalid."""
    g = dict(cfg.get("game", {}))
    name = g.get("preset", "classic")
    if name not in PRESETS:
        raise ValueError(f"[game] preset {name!r} is not one of {sorted(PRESETS)}")
    rb = tomllib.loads(PRESETS[name])
    own = g.pop("rules", [])
    rules = ([] if g.get("replace_rules") else rb.get("rules", [])) + own
    rb.update({k: v for k, v in g.items() if k != "replace_rules"})
    rb["preset"], rb["rules"] = name, rules
    rb.setdefault("clawback", True)
    errs = []
    if rb.get("goal", "most_points") not in GOALS:
        errs.append(f"goal must be one of {sorted(GOALS)}")
    if rb.get("goal") == "first_to" and not rb.get("target"):
        errs.append("goal first_to needs a target")
    for i, r in enumerate(rules):
        on = r.get("on", "")
        if on not in TRIGGERS and not on.startswith("act:"):
            errs.append(f"rule {i + 1}: unknown trigger {on!r}")
        if r.get("verb", "none") not in VERBS:
            errs.append(f"rule {i + 1}: unknown verb {r.get('verb')!r} (one of {', '.join(VERBS)})")
        for k in ("if", "points"):
            if isinstance(r.get(k), str):
                try:
                    _check(r[k])
                except (SyntaxError, ValueError) as e:
                    errs.append(f"rule {i + 1} {k}: {e}")
        if r.get("per", "player") not in ("player", "player_event"):
            errs.append(f"rule {i + 1}: per must be player or player_event")
    if errs:
        raise ValueError("[game] is invalid:\n  " + "\n  ".join(errs))
    return rb


def describe(rb: dict) -> dict:
    """What the town's 'How to play' page shows."""
    return {"preset": rb["preset"], "goal": rb.get("goal", "most_points"), "goal_text": GOALS[rb.get("goal", "most_points")],
            "target": rb.get("target"), "hold_points_per_hour": rb.get("hold_points_per_hour", 0),
            "milestones": rb.get("milestones", []), "clawback": rb.get("clawback", True),
            "rules": [{k: r.get(k) for k in ("on", "if", "verb", "points", "label", "cap", "per", "trust")} for r in rb["rules"]],
            "triggers": TRIGGERS, "verbs": {k: {"icon": v[0], "text": v[1]} for k, v in VERBS.items()}}


# ------------------------------------------------------------------------------------------------ engine
class Game:
    """Feed it events in order; it returns the game actions each one causes. Deterministic: the same feed and
    rulebook always give the same actions, so live, replay and export agree."""

    def __init__(self, cfg: dict):
        self.rb = rulebook(cfg)
        self.ev = {e["key"]: e for e in cfg.get("events", [])}
        self.rules = [dict(r, _if=_check(r["if"]) if isinstance(r.get("if"), str) else None,
                           _pts=_check(r["points"]) if isinstance(r.get("points"), str) else None)
                      for r in self.rb["rules"]]
        self.points, self.breakdown = {}, {}
        self.best, self.leader, self.valid_on = {}, {}, {}
        self.districts, self.seen, self.paid, self.by_attempt, self.owner = {}, set(), {}, {}, {}
        self.winner, self.hold, self.last_t = None, {}, None
        self.recs = {}                                # event -> [(player, score, attempt)] valid, for rulings

    def district(self, key):
        return self.ev.get(key, {}).get("district", "main")

    # facts for one event -> [(trigger, player, ctx)]
    def facts(self, e: dict) -> list:
        k, p, out = e.get("kind"), e.get("player"), []
        if p and p not in self.seen:
            self.seen.add(p); out.append(("join", p, {}))
        ek = e.get("event")
        base = {"player": p, "event": ek, "district": self.district(ek) if ek else None,
                "hardware": self.ev.get(ek, {}).get("hardware") if ek else None, "attempt": e.get("attempt")}
        if k == "submit":
            out.append(("submit", p, base))
        elif k == "round" and not e.get("warmup"):
            out.append(("round_ok" if e.get("ok") else "round_fail", p, dict(base, ratio=e.get("ratio"))))
        elif k == "record":
            self.owner[e.get("attempt")] = (p, ek)
            if e.get("status") != "valid" or e.get("score") is None:
                out.append(("fail", p, base))
            else:
                s = float(e["score"]); pb = self.best.get((p, ek)); L = self.leader.get(ek)
                self.recs.setdefault(ek, []).append((p, s, e.get("attempt")))
                self.valid_on.setdefault(ek, set()).add(p)
                ds = self.districts.setdefault(p, set()); new_d = base["district"] not in ds; ds.add(base["district"])
                ctx = dict(base, score=s, prev_best=pb or 0, gain=s / pb if pb else 1.0, crowd=len(self.valid_on[ek]),
                           prev_record=L[1] if L else 0, record_gain=s / L[1] if L else s,
                           target=L[0] if L and L[0] != p else None, districts=len(ds))
                out.append(("valid", p, ctx))
                if pb is None or s > pb:
                    out.append(("personal_best", p, ctx)); self.best[(p, ek)] = s
                if s > 1 and (pb is None or pb <= 1):
                    out.append(("beats_bar", p, ctx))
                for m in self.rb.get("milestones", []):
                    if s >= m and (pb is None or pb < m):
                        out.append(("milestone", p, dict(ctx, milestone=m)))
                if L is None:
                    out.append(("first_on_event", p, ctx))
                if L is None or s > L[1]:
                    out.append(("event_record", p, ctx))
                    if L is not None and L[0] != p:
                        out.append(("overtake", p, ctx))
                    self._accrue(e.get("t")); self.leader[ek] = (p, s, e.get("attempt"))
                if new_d:
                    out.append(("new_district", p, ctx))
                    if len(ds) >= 2:
                        out.append(("generalist", p, ctx))
        elif k == "ruling" and e.get("status") == "invalid":
            who, ek2 = self.owner.get(e.get("attempt"), (None, None))
            if who:
                out.append(("revoked", who, {"player": who, "event": ek2, "district": self.district(ek2), "attempt": e.get("attempt")}))
        elif k == "say":
            out.append(("say", p, dict(base, text=e.get("text", ""))))
        elif k == "act":
            nm = e.get("name", "")
            ctx = dict(base, **{kk: vv for kk, vv in e.items() if kk not in ("kind", "t", "by")})
            out.append((f"act:{nm}" if e.get("by") == "referee" else f"unverified:{nm}", p, ctx))
        return out

    def _accrue(self, t):
        """Points for holding records over time (hold_points_per_hour), credited up to time t."""
        rate = self.rb.get("hold_points_per_hour", 0)
        if not rate or not t:
            self.last_t = t or self.last_t; return
        import datetime as dt
        tt = dt.datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ")
        if self.last_t:
            h = (tt - dt.datetime.strptime(self.last_t, "%Y-%m-%dT%H:%M:%SZ")).total_seconds() / 3600
            for (pl, _s, _a) in self.leader.values():
                self.hold[pl] = self.hold.get(pl, 0) + rate * max(h, 0)
                self.points[pl] = self.points.get(pl, 0) + rate * max(h, 0)
        self.last_t = t

    def feed(self, e: dict) -> list[dict]:
        acts = []
        trusted_kinds = ("submit", "round", "record", "ruling", "act")
        for trig, p, ctx in self.facts(e):
            if trig == "revoked" and self.rb.get("clawback", True):
                back = self.by_attempt.pop(ctx.get("attempt"), 0)
                if back:
                    acts.append(self._pay(e, p, "rubble", -back, f"a ruling takes back {back:g} points from {p}", "clawback", ctx))
                ek = ctx["event"]                     # the record no longer counts: recompute leader and best
                self.recs[ek] = [x for x in self.recs.get(ek, []) if x[2] != ctx.get("attempt")]
                rest = self.recs[ek]
                if rest:
                    self.leader[ek] = max(rest, key=lambda x: x[1])
                else:
                    self.leader.pop(ek, None)
                mine = [x[1] for x in rest if x[0] == p]
                if mine:
                    self.best[(p, ek)] = max(mine)
                else:
                    self.best.pop((p, ek), None)
            for i, r in enumerate(self.rules):
                if r["on"] != trig:
                    continue
                player_written = e.get("kind") not in trusted_kinds or (e.get("kind") == "act" and e.get("by") != "referee")
                if player_written and r.get("trust") != "player" and trig != "join":
                    continue
                c = dict(ctx, player=p)
                if r["_if"] is not None and not _eval(r["_if"], c):
                    continue
                key = (i, p, c.get("event")) if r.get("per") == "player_event" else (i, p)
                if r.get("cap") is not None and self.paid.get(key, 0) >= r["cap"]:
                    continue
                self.paid[key] = self.paid.get(key, 0) + 1
                pts = _eval(r["_pts"], c) if r["_pts"] is not None else (r.get("points") or 0)
                pts = round(float(pts), 1)
                acts.append(self._pay(e, p, r.get("verb", "none"), pts, _label(r.get("label") or "", c), trig, c))
        if e.get("kind") == "record":
            self._accrue(e.get("t"))
        return acts

    def _pay(self, e, p, verb, pts, label, trig, ctx):
        self.points[p] = self.points.get(p, 0) + pts
        b = self.breakdown.setdefault(p, {}); b[verb] = b.get(verb, 0) + pts
        if ctx.get("attempt") and trig not in ("clawback", "revoked"):
            self.by_attempt[ctx["attempt"]] = self.by_attempt.get(ctx["attempt"], 0) + pts
        if self.rb.get("goal") == "first_to" and not self.winner and self.points[p] >= self.rb["target"]:
            self.winner = {"player": p, "t": e.get("t")}
        a = {"verb": verb, "player": p, "points": pts, "label": label, "on": trig}
        for k in ("event", "district", "target"):
            if ctx.get(k) is not None:
                a[k] = ctx[k]
        return a

    def standings(self) -> dict:
        rows = sorted(self.points.items(), key=lambda kv: -kv[1])
        win = self.winner
        if self.rb.get("goal") == "most_points" and rows:
            win = {"player": rows[0][0], "provisional": True}
        return {"goal": self.rb.get("goal"), "target": self.rb.get("target"), "winner": win,
                "points": [{"player": p, "points": round(v, 1), "hold": round(self.hold.get(p, 0), 1),
                            "by_verb": {k: round(x, 1) for k, x in self.breakdown.get(p, {}).items()}} for p, v in rows]}


def annotate(cfg: dict, history: list[dict]) -> tuple[list[dict], dict]:
    """Attach `game` (the actions each event causes) to a copy of every event; return (history, standings)."""
    gm = Game(cfg)
    out = []
    for e in history:
        a = gm.feed(e)
        out.append(dict(e, game=a) if a else e)
    return out, gm.standings()
