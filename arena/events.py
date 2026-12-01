"""The match feed: one append-only JSONL file per arena (`events.jsonl`), written by the referee, the players
(`arena say`) and the coordinator (`arena rule`, `arena announce`). The live view tails it; a replay plays it back.

Event kinds (all carry "t" = ISO time, "kind", and usually "player" / "event"):
  season_open      {name, season, players, events}
  say              {player, text, tag}            a player's stated strategy / plan / insight (untrusted, displayed only)
  submit           {player, event, entry, attempt_hint}
  round            {player, event, round, of, ok, ratio}
  record           {player, event, attempt, status, score, best, solution?, fails}
  rejected         {player, why}
  ruling           {attempt, status, why}
  announce         {text}
  act              {player, event, name, value?, ..., by}   a domain action: by="referee" when the problem reported it
                                                              while scoring (verified); by="player" from `arena act`
"""
from __future__ import annotations
import json, os, threading
from .core import utcnow

_lock = threading.Lock()


def path(cfg: dict) -> str:
    return os.path.join(cfg["_root"], "events.jsonl")


def emit(cfg: dict, kind: str, **fields) -> dict:
    ev = {"t": utcnow(), "kind": kind, **fields}
    line = json.dumps(ev, separators=(",", ":"))
    with _lock, open(path(cfg), "a") as f:
        f.write(line + "\n")
    return ev


def read(cfg: dict) -> list[dict]:
    p = path(cfg)
    if not os.path.exists(p):
        return []
    out = []
    for line in open(p):
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return out
