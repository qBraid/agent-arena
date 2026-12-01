"""Showtime: the broadcast layer that turns a season into a sporting event, and the FAN SCORE that pays players
for keeping viewers entertained.

The science is untouched: the referee's records, the bar, the season score and the rulebook's points stay exactly
as they are. Showtime only reads the feed (plus the rulebook's game actions) and derives *moments* (what a
commentator would shout about) and *fans* (a separate, second leaderboard). Deterministic: the same feed always
gives the same moments and fans, so live, replay and export agree.

Event kinds Showtime adds (all player-written unless noted; displayed, never executed):
  status {player, phase, text?}       what the player is doing now: think | code | test | profile | debug | rest
  show   {player, act, ...}           a show action:
           act = "emote"  {emote}                    dance | flex | wave | cry | shock | bow
           act = "taunt"  {target, event?, text}     call out a rival
           act = "call"   {event, goal, within_min, text?}   "I will score >= goal on event within N minutes"
           act = "hype"   {text}                     a line for the crowd
  cheer  {player, by: "viewer"}       a viewer cheers a player (written by the live server, rate-limited)
  clock  {ends, text?}                coordinator: when the session ends (the countdown); by the coordinator

Moments (attached to events as e["show"]["moments"]): first_blood, record, overtake, photo_finish, near_miss,
streak, on_fire, lead_change, comeback, call_made, call_won, call_busted, revenge, backed_up, cheer, spam,
final_minutes, show (an emote/taunt/hype that passed the rate limit).

FAN SCORE (the entertainment metric). What it rewards, and why it cannot be farmed:
  * a CALL is a public, verifiable promise about the real problem. Made: +3. Won (the referee records score >= goal
    on that event before the deadline): 30 + 300 x (goal / record when called - 1), capped at 150. Busted: -15.
    The goal must beat the current record, one open call per player, deadline 1-30 minutes.
    So the biggest fan prize goes to agents who make bold claims AND deliver real progress.
  * a TAUNT is +3; if the taunted player then takes a record from the taunter within 10 minutes, it is REVENGE
    (target +25, taunter -10); if the taunter takes the target's record instead, BACKED UP (+15).
  * emotes and hype lines: +2 / k for the k-th show in 5 minutes (diminishing returns).
  * rate limit: one show per player per SHOW_GAP seconds; anything faster is ignored and costs 3 fans (spam).
  * cheers from viewers: +1 each, at most 30 per player per 5 minutes.
  * the race itself: first blood +5, record +4, overtake +8, photo finish +10, streak +5, on fire +10,
    comeback +15, near miss +2 (the crowd loves a near miss).
"""
from __future__ import annotations
import datetime as dt

SHOW_GAP = 20          # seconds between show actions per player
TAUNT_WINDOW = 600     # seconds a taunt stays live
CALL_MAX_MIN = 30
NEAR = 0.03            # within 3 % of the record = near miss
PHOTO = 0.01           # a record taken by less than 1 % = photo finish
FANS = {"first_blood": 5, "record": 4, "overtake": 8, "photo_finish": 10, "streak": 5, "on_fire": 10,
        "comeback": 15, "near_miss": 2, "call_made": 3, "call_busted": -15, "revenge": 25, "backed_up": 15,
        "taunt": 3, "spam": -3, "cheer": 1}
EMOTES = ("dance", "flex", "wave", "cry", "shock", "bow")
PHASES = ("think", "code", "test", "profile", "debug", "rest")


def _ts(t):
    try:
        return dt.datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ").timestamp()
    except Exception:
        return None


class Show:
    def __init__(self, cfg: dict):
        self.events = {e["key"] for e in cfg.get("events", [])}
        self.fans, self.stats = {}, {}
        self.record = {}            # event -> (player, score)
        self.best = {}              # (player, event) -> score
        self.streak = {}            # player -> consecutive personal bests
        self.last_show, self.recent_shows = {}, {}
        self.taunts = []            # [(t, taunter, target, event or None)]
        self.calls = {}             # player -> {event, goal, deadline, base, t, text}
        self.cheers = {}            # player -> [t...]
        self.points_leader, self.lead_changes, self.was_last, self.last_lead_t = None, 0, set(), -1e18
        self.clock, self.final_flag = None, False
        self.first_blood = False

    # ---------------------------------------------------------------------------------------------- helpers
    def _fan(self, out, p, kind, delta=None, **kw):
        d = FANS.get(kind, 0) if delta is None else delta
        if p:
            self.fans[p] = round(self.fans.get(p, 0) + d, 1)
            st = self.stats.setdefault(p, {"calls_won": 0, "calls_busted": 0, "shows": 0, "cheers": 0})
            if kind == "call_won": st["calls_won"] += 1
            if kind == "call_busted": st["calls_busted"] += 1
        m = {"kind": kind, "player": p, "fans": d, **{k: v for k, v in kw.items() if v is not None}}
        out.append(m)
        return m

    def _expire_calls(self, now, out):
        for p, c in list(self.calls.items()):
            if now is not None and now > c["deadline"]:
                del self.calls[p]
                self._fan(out, p, "call_busted", event=c["event"], goal=c["goal"],
                          text=f"{p}'s call on {c['event']} ({c['goal']:.3g}×) runs out")

    # ---------------------------------------------------------------------------------------------- feed
    def feed(self, e: dict, game_acts: list | None = None, points: dict | None = None) -> dict | None:
        k, p, now, out = e.get("kind"), e.get("player"), _ts(e.get("t")), []
        self._expire_calls(now, out)
        if self.clock and now is not None and not self.final_flag and self.clock - now <= 120:
            self.final_flag = True
            out.append({"kind": "final_minutes", "player": None, "fans": 0, "text": "Two minutes left!"})
        if k == "clock":
            self.clock = _ts(e.get("ends")); self.final_flag = False
        elif k == "record" and e.get("status") == "valid" and e.get("score") is not None:
            self._record(e, p, float(e["score"]), now, out)
        elif k == "record":
            self.streak[p] = 0
        elif k == "show":
            self._show(e, p, now, out)
        elif k == "cheer":
            ts = [x for x in self.cheers.get(p, []) if now is None or now - x < 300]
            if len(ts) < 30:
                ts.append(now or 0); self.stats.setdefault(p, {"calls_won": 0, "calls_busted": 0, "shows": 0, "cheers": 0})["cheers"] += 1
                self._fan(out, p, "cheer")
            self.cheers[p] = ts
        if points:
            self._points(points, out, now)
        if not out:
            return None
        return {"moments": out, "fans": {m["player"]: m["fans"] for m in out if m.get("player") and m["fans"]}}

    def _record(self, e, p, s, now, out):
        ek = e.get("event"); pb = self.best.get((p, ek)); R = self.record.get(ek)
        if not self.first_blood:
            self.first_blood = True
            self._fan(out, p, "first_blood", event=ek, score=s, text=f"First blood: {p} puts up the first score")
        if pb is None:
            self.best[(p, ek)] = s                    # a first score on an event is not an improvement streak
        elif s > pb:
            self.best[(p, ek)] = s
            self.streak[p] = self.streak.get(p, 0) + 1
            n = self.streak[p]
            if n == 3:
                self._fan(out, p, "streak", n=n, text=f"{p}: three personal bests in a row")
            elif n == 5:
                self._fan(out, p, "on_fire", n=n, text=f"{p} is ON FIRE: five personal bests in a row")
        else:
            self.streak[p] = 0
        if R is None or s > R[1]:
            prev = R
            self.record[ek] = (p, s)
            if prev and prev[0] != p:
                kind = "photo_finish" if s / prev[1] - 1 < PHOTO else "overtake"
                self._fan(out, p, kind, event=ek, score=s, target=prev[0], margin=s / prev[1] - 1,
                          text=f"{p} takes {ek} from {prev[0]} by {100 * (s / prev[1] - 1):.1f}%")
                self._taunt_resolve(p, prev[0], ek, now, out)
            else:
                self._fan(out, p, "record", event=ek, score=s, margin=(s / prev[1] - 1) if prev else None,
                          text=f"{p} {'extends' if prev else 'sets'} the {ek} record: {s:.3g}×")
        elif R and R[0] != p and s >= R[1] * (1 - NEAR):
            self._fan(out, p, "near_miss", event=ek, score=s, target=R[0], margin=s / R[1] - 1,
                      text=f"So close: {p} is {100 * (1 - s / R[1]):.1f}% short of {R[0]}'s {ek} record")
        c = self.calls.get(p)
        if c and c["event"] == ek and s >= c["goal"] and (now is None or now <= c["deadline"]):
            del self.calls[p]
            bonus = min(150.0, 30 + 300 * (c["goal"] / c["base"] - 1))
            self._fan(out, p, "call_won", delta=round(bonus, 1), event=ek, goal=c["goal"], score=s,
                      text=f"CALLED IT! {p} promised {c['goal']:.3g}× on {ek} and delivers {s:.3g}×")

    def _taunt_resolve(self, winner, loser, ek, now, out):
        keep = []
        for (t, taunter, target, tev) in self.taunts:
            live = now is None or now - t <= TAUNT_WINDOW
            if live and taunter == loser and target == winner and (tev in (None, ek)):
                self._fan(out, winner, "revenge", event=ek, target=loser, text=f"Revenge! {winner} answers {loser}'s taunt on {ek}")
                self._fan(out, loser, "taunt_backfire", delta=-10, event=ek, text=f"{loser}'s taunt backfires")
            elif live and taunter == winner and target == loser and (tev in (None, ek)):
                self._fan(out, winner, "backed_up", event=ek, target=loser, text=f"{winner} backs up the trash talk on {ek}")
            elif live:
                keep.append((t, taunter, target, tev))
        self.taunts = keep

    def _show(self, e, p, now, out):
        act = e.get("act")
        last = self.last_show.get(p)
        if last is not None and now is not None and now - last < SHOW_GAP:
            self._fan(out, p, "spam", act=act, text=f"{p} is spamming the crowd")
            return
        self.last_show[p] = now
        st = self.stats.setdefault(p, {"calls_won": 0, "calls_busted": 0, "shows": 0, "cheers": 0}); st["shows"] += 1
        if act == "call":
            ek, goal, within = e.get("event"), e.get("goal"), e.get("within_min")
            R = self.record.get(ek)
            try:
                goal, within = float(goal), float(within)
            except (TypeError, ValueError):
                return
            if ek not in self.events or p in self.calls or not (1 <= within <= CALL_MAX_MIN) or (R and goal <= R[1]):
                self._fan(out, p, "call_refused", delta=-2, event=ek, goal=goal,
                          text=f"{p}'s call is refused (it must beat the current record, one open call at a time)")
                return
            base = R[1] if R else max(goal / 1.2, 1e-9)
            self.calls[p] = {"event": ek, "goal": goal, "deadline": (now or 0) + 60 * within, "base": base,
                             "t": e.get("t"), "text": e.get("text", "")}
            self._fan(out, p, "call_made", event=ek, goal=goal, within_min=within, deadline_s=60 * within,
                      text=e.get("text") or f"{p} calls it: {goal:.3g}× on {ek} within {within:g} min")
            return
        if act == "taunt":
            self.taunts.append((now, p, e.get("target"), e.get("event")))
            self._fan(out, p, "taunt", target=e.get("target"), event=e.get("event"), text=e.get("text", ""))
            return
        recent = [x for x in self.recent_shows.get(p, []) if now is None or now - x < 300] + [now or 0]
        self.recent_shows[p] = recent
        self._fan(out, p, "show", delta=round(2 / len(recent), 2), act=act, emote=e.get("emote"), text=e.get("text", ""))

    def _points(self, points, out, now=None):
        if len(points) < 2:
            return
        rows = sorted(points.items(), key=lambda kv: -kv[1])
        if len(rows) >= 4 and rows[-1][1] < 0.6 * rows[0][1] and rows[0][1] >= 200:
            self.was_last.add(rows[-1][0])           # really behind, once the race has started
        lead = rows[0][0]
        if self.points_leader is not None and lead != self.points_leader:
            if rows[0][1] < 1.02 * rows[1][1] or (now is not None and now - self.last_lead_t < 45):
                return                                 # a real lead (2 %), and at most one lead change per 45 s
        if lead != self.points_leader and rows[0][1] > rows[1][1]:
            self.last_lead_t = now or 0
            prev = self.points_leader; self.points_leader = lead
            if prev is not None:
                self.lead_changes += 1
                if lead in self.was_last:
                    self.was_last.discard(lead)
                    self._fan(out, lead, "comeback", target=prev, text=f"What a comeback: {lead} goes from last to first")
                else:
                    out.append({"kind": "lead_change", "player": lead, "fans": 0, "target": prev, "n": self.lead_changes,
                                "text": f"{lead} takes the overall lead from {prev}"})

    def standings(self) -> dict:
        rows = sorted(set(self.fans) | set(self.stats), key=lambda p: -self.fans.get(p, 0))
        return {"fans": [{"player": p, "fans": self.fans.get(p, 0), **self.stats.get(p, {})} for p in rows],
                "open_calls": [{"player": p, **c} for p, c in self.calls.items()],
                "clock_ends": self.clock, "lead_changes": self.lead_changes,
                "records": {k: {"player": v[0], "score": v[1]} for k, v in self.record.items()}}


def annotate(cfg: dict, history: list[dict]) -> tuple[list[dict], dict, dict]:
    """Game actions and Showtime moments for every event: (history, game standings, show standings)."""
    from . import game as GM
    gm, sh, out = GM.Game(cfg), Show(cfg), []
    for e in history:
        a = gm.feed(e)
        s = sh.feed(e, a, gm.points if a else None)
        x = dict(e)
        if a: x["game"] = a
        if s: x["show"] = s
        out.append(x)
    return out, gm.standings(), sh.standings()
