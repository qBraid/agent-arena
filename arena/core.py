"""Config, fingerprints, records and standings. Pure stdlib, no network."""
from __future__ import annotations
import hashlib, json, math, os, time, tomllib, glob, datetime as dt

PROTOCOL = "qbraid-agent-arena/1"


def utcnow() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_config(path: str = "arena.toml") -> dict:
    with open(path, "rb") as f:
        cfg = tomllib.load(f)
    cfg["_root"] = os.path.dirname(os.path.abspath(path))
    cfg["_path"] = os.path.abspath(path)
    errs = validate(cfg)
    if errs:
        raise SystemExit("arena.toml is invalid:\n  " + "\n  ".join(errs))
    return cfg


def validate(cfg: dict) -> list[str]:
    e = []
    for sec in ("arena", "scoring", "close", "events", "players"):
        if sec not in cfg:
            e.append(f"missing [{sec}]")
    if e:
        return e
    keys = [ev.get("key") for ev in cfg["events"]]
    if len(set(keys)) != len(keys):
        e.append("event keys must be unique")
    for ev in cfg["events"]:
        if ev.get("better") not in ("higher", "lower"):
            e.append(f"event {ev.get('key')}: better must be 'higher' or 'lower'")
    for k in cfg["scoring"].get("season_score", []):
        if k not in keys:
            e.append(f"season_score names unknown event {k}")
    for k in cfg["close"].get("require", []) + cfg["close"].get("hidden", []):
        if k not in keys:
            e.append(f"[close] names unknown event {k}")
    names = [p.get("name") for p in cfg["players"]]
    if len(set(names)) != len(names):
        e.append("player names must be unique")
    for p in cfg["players"]:
        if not p.get("tool"):
            e.append(f"player {p.get('name')}: tool is required (claude, codex, codeq, or any label for a bot/script)")
    if cfg["scoring"].get("aggregate", "median") not in ("median", "best"):
        e.append("aggregate must be median or best")
    try:
        from .game import rulebook
        rulebook(cfg)
    except ValueError as x:
        e.append(str(x))
    return e


def tree_fingerprint(folder: str) -> tuple[str, int]:
    """sha256 over the sorted (relative path, file sha256) pairs, skipping caches. Same bytes -> same id."""
    items = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in ("__pycache__", ".git"))
        for fn in sorted(files):
            if fn.endswith(".pyc"):
                continue
            p = os.path.join(root, fn)
            h = hashlib.sha256(open(p, "rb").read()).hexdigest()
            items.append(f"{os.path.relpath(p, folder)}\0{h}")
    return hashlib.sha256("\n".join(items).encode()).hexdigest(), len(items)


def ratio(value: float, bar: float, better: str) -> float:
    """Speed-up style ratio, always 'bigger is better': value/bar for higher-is-better, bar/value otherwise."""
    if value is None or bar in (None, 0):
        return float("nan")
    return value / bar if better == "higher" else bar / value


def geomean(xs: list[float]) -> float | None:
    xs = [x for x in xs if x and x > 0 and math.isfinite(x)]
    return math.exp(sum(map(math.log, xs)) / len(xs)) if xs else None


def write_record(cfg: dict, rec: dict) -> str:
    d = os.path.join(cfg["_root"], cfg["arena"].get("records", "records"), rec["player"])
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"{rec['event']}_{rec['attempt']}.json")
    with open(path, "w") as f:
        json.dump(rec, f, indent=1)
    with open(os.path.join(cfg["_root"], cfg["arena"].get("records", "records"), "ledger.jsonl"), "a") as f:
        f.write(json.dumps({k: rec[k] for k in ("attempt", "time", "player", "event", "status", "score",
                                                 "fingerprint")}) + "\n")
    return path


def load_records(cfg: dict) -> list[dict]:
    out = []
    for p in glob.glob(os.path.join(cfg["_root"], cfg["arena"].get("records", "records"), "*", "*.json")):
        try:
            out.append(json.load(open(p)))
        except Exception:
            pass
    rul = rulings(cfg)
    for r in out:                                   # rulings override a record's status (e.g. withdrawn)
        if r["attempt"] in rul:
            r["status"], r["ruling"] = rul[r["attempt"]]
    return sorted(out, key=lambda r: r["time"])


def rulings(cfg: dict) -> dict:
    """RULINGS.jsonl lines: {"attempt": id, "status": "invalid"|"valid", "why": "...", "time": ..., "by": ...}."""
    p = os.path.join(cfg["_root"], "RULINGS.jsonl")
    out = {}
    if os.path.exists(p):
        for line in open(p):
            if line.strip():
                j = json.loads(line)
                out[j["attempt"]] = (j["status"], j.get("why", ""))
    return out


def standings(cfg: dict, records: list[dict] | None = None, at: str | None = None) -> dict:
    """Leader per event (best valid score), season score per the pre-registered definition, close-rule state."""
    records = load_records(cfg) if records is None else records
    valid = [r for r in records if r["status"] == "valid" and (at is None or r["time"] <= at)]
    leaders = {}
    for ev in cfg["events"]:
        rs = [r for r in valid if r["event"] == ev["key"] and r.get("score") is not None]
        if rs:
            b = max(rs, key=lambda r: r["score"])
            leaders[ev["key"]] = {"player": b["player"], "score": b["score"], "attempt": b["attempt"], "time": b["time"]}
    keys = cfg["scoring"].get("season_score", [])
    have = [leaders[k]["score"] for k in keys if k in leaders]
    season = geomean(have) if len(have) == len(keys) else None
    # close rule: every required event has a record and none improved > stall_pct within stall_hours
    c = cfg["close"]
    now = dt.datetime.now(dt.timezone.utc) if at is None else dt.datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    horizon = (now - dt.timedelta(hours=c.get("stall_hours", 48))).strftime("%Y-%m-%dT%H:%M:%SZ")
    stalled, missing = True, [k for k in c.get("require", []) if k not in leaders]
    for k in c.get("require", []):
        if k not in leaders:
            continue
        before = [r["score"] for r in valid if r["event"] == k and r["time"] <= horizon and r.get("score")]
        if not before or leaders[k]["score"] > max(before) * (1 + c.get("stall_pct", 3.0) / 100):
            stalled = False
    return {"leaders": leaders, "season_score": season, "season_factors": keys,
            "partial_season_score": geomean(have), "close_ready": (not missing) and stalled, "missing": missing,
            "n_records": len(records), "n_valid": len(valid)}
