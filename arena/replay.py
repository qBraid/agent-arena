"""Build the race replay (one self-contained HTML file) from the referee's records and the rulings."""
from __future__ import annotations
import datetime as dt, json, os
from .core import load_records, standings, rulings

HERE = os.path.dirname(os.path.abspath(__file__))


def _shift(ts: str, minutes: int) -> str:
    t = dt.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ") + dt.timedelta(minutes=minutes)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def season_data(cfg: dict, title: str | None = None) -> dict:
    recs = load_records(cfg)
    rul = {}
    p = os.path.join(cfg["_root"], "RULINGS.jsonl")
    if os.path.exists(p):
        for line in open(p):
            if line.strip():
                j = json.loads(line); rul[j["attempt"]] = j
    out = []
    for r in recs:
        st = {"valid": "verified", "failed": "failed", "invalid": "invalid"}.get(r["status"], "passed")
        j = rul.get(r["attempt"])
        out.append(dict(e=r["event"], p=r["player"], t=r["time"], job=r["attempt"], folder=r["entry"],
                        ms=None, med=None, x=r.get("score") if r.get("score") is not None else r.get("score_best"),
                        st=st, vt=j["time"] if (j and j["status"] == "invalid") else None,
                        note=(j or {}).get("why") or "; ".join(r.get("fails", [])[:2]), roof=None))
    out = [o for o in out if o["x"]]
    times = [o["t"] for o in out] or [dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")]
    a = cfg["arena"]
    s = standings(cfg, recs)
    fin = [f"{k}: {v['player']} at {v['score']:.3f}x" for k, v in s["leaders"].items()]
    if s["season_score"]:
        fin.append(f"Season score {s['season_score']:.3f}x (geomean over {', '.join(cfg['scoring']['season_score'])})")
    return dict(label=f"Season {a.get('season', 1)}", title=title or f"{a['name']}, season {a.get('season', 1)}",
                players=[p["name"] for p in cfg["players"]],
                events=[dict(k=e["key"], name=e["name"], bar=e.get("bar", "")) for e in cfg["events"]],
                recs=out, ann=[], finale=fin, t0=_shift(min(times), -20), t1=_shift(max(times), 20), practice=0,
                metric="× over the bar", score=cfg["scoring"]["season_score"], finaleTitle="Standings at the end of the records",
                scoreTitle="Season score, live (pre-registered in arena.toml)", playSeconds=90,
                notes=("<b>How to read it.</b> Each dot is one attempt scored by the referee, placed at the time it was "
                       "scored. × is the attempt's score against the frozen bar (higher is better). The crown is the best "
                       "valid record; a record invalidated by a ruling keeps the crown only until the ruling. "
                       f"<b>Source:</b> {len(out)} records in {a.get('records', 'records')}/ and RULINGS.jsonl."))


def build(cfg: dict, out_path: str, title: str | None = None, extra_seasons: dict | None = None) -> str:
    data = {"seasons": {f"s{cfg['arena'].get('season', 1)}": season_data(cfg, title)}}
    if extra_seasons:
        data["seasons"].update(extra_seasons)
    tpl = open(os.path.join(HERE, "replay_template.html")).read()
    html = tpl.replace("/*DATA*/null", json.dumps(data).replace("<", "\\u003c"))
    out = os.path.abspath(out_path)
    open(out, "w").write(html)
    return out
