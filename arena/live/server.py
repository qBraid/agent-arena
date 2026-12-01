"""`python -m arena live`: serve the match view (2D Agent Town by default, or the 3D stadium) and stream the arena's events.jsonl to it.

    python -m arena live --port 8765            # live: the view follows events as they are written
    qbraid-canvas --port 8765 --id arena-live   # show it in the Lab's Agent Canvas

Endpoints: /            the view: town.html (2D Agent Town) or, with --view stadium, index.html + app.js (3D, on hold)
           /stadium     the 3D stadium, whichever view is the default
           /api/state   config summary, per-event field scenes, every event so far
           /api/events  Server-Sent Events: new lines of events.jsonl as they are appended
           POST /api/cheer {"player": name}   a viewer cheers a player (appends a `cheer` event; 1 per 2 s per viewer)
The server never runs entry code; the only thing it writes is viewer cheers (disable with --no-cheers).
"""
from __future__ import annotations
import http.server, json, os, socketserver, threading, time, urllib.parse
from .. import events as EV
from ..core import standings
from ..problem import load_problem
from .. import game as GM
from .. import show as SH

HERE = os.path.dirname(os.path.abspath(__file__))


def raid_config(cfg: dict) -> dict:
    """Boss Raid settings from arena.toml [raid] (pre-registered): the goal ratio that empties the boss's health bar,
    and optional boss names per district. Health per event = remaining log-distance from max(1, record) to the goal."""
    r = dict(cfg.get("raid", {}))
    r.setdefault("goal", 10.0)
    r.setdefault("bosses", {})
    r["preregistered"] = "raid" in cfg
    return r


def state(cfg: dict) -> dict:
    pr = load_problem(os.path.join(cfg["_root"], cfg["arena"]["problem"]))
    scenes = {}
    for ev in cfg["events"]:
        try:
            scenes[ev["key"]] = pr.scene(ev)
        except Exception as e:                      # a broken scene must not break the broadcast
            scenes[ev["key"]] = {"type": "skyline", "error": str(e)}
    history, game_standings, show_standings = SH.annotate(cfg, EV.read(cfg))
    return {"mode": "live", "arena": cfg["arena"]["name"], "season": cfg["arena"].get("season", 1),
            "title": cfg["arena"].get("description", ""), "simulated": bool(cfg["arena"].get("simulated")),
            "players": [{"name": p["name"], "tool": p.get("tool", ""), "model": p.get("model", ""),
                         "district": p.get("district")} for p in cfg["players"]],
            "events": [{"key": e["key"], "name": e["name"], "better": e["better"], "bar": e.get("bar", ""),
                        "district": e.get("district", "main"), "hardware": e.get("hardware")} for e in cfg["events"]],
            "districts": cfg.get("districts", []),
            "season_score": cfg["scoring"].get("season_score", []), "hidden": cfg["close"].get("hidden", []),
            "scenes": scenes, "history": history, "standings": standings(cfg),
            "game": GM.describe(GM.rulebook(cfg)), "game_standings": game_standings,
            "show_standings": show_standings, "cheers": True, "raid": raid_config(cfg)}


def serve(cfg: dict, port: int = 8765, replay: bool = False, speed: float = 60.0, view: str = "town", cheers: bool = True):
    epath = EV.path(cfg)
    last_cheer = {}                                  # viewer -> last cheer time (2 s rate limit per viewer)

    class H(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=HERE, **k)

        def log_message(self, *a):
            pass

        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            if u.path.rstrip("/").endswith("/api/state"):
                body = json.dumps(dict(state(cfg), mode="replay" if replay else "live", speed=speed)).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
            if u.path.rstrip("/").endswith("/api/events"):
                q = urllib.parse.parse_qs(u.query); start = int(q.get("from", ["0"])[0])
                self.send_response(200); self.send_header("Content-Type", "text/event-stream")
                self.send_header("Connection", "keep-alive"); self.end_headers()
                n, last_ping = 0, time.time()
                gm, sh, fed = GM.Game(cfg), SH.Show(cfg), 0   # annotate new lines: game actions + Showtime moments
                try:
                    while True:
                        lines = open(epath).read().splitlines() if os.path.exists(epath) else []
                        for i in range(fed, len(lines)):
                            if not lines[i].strip():
                                continue
                            try:
                                ev = json.loads(lines[i])
                            except json.JSONDecodeError:
                                continue
                            acts = gm.feed(ev)
                            mo = sh.feed(ev, acts, gm.points if acts else None)
                            if i >= start:
                                x = dict(ev)
                                if acts: x["game"] = acts
                                if mo: x["show"] = mo
                                out = json.dumps(x, separators=(",", ":"))
                                self.wfile.write(f"id: {i}\ndata: {out}\n\n".encode())
                        fed = len(lines)
                        n = max(n, len(lines)); start = max(start, n)
                        if time.time() - last_ping > 15:
                            self.wfile.write(b": ping\n\n"); last_ping = time.time()
                        self.wfile.flush(); time.sleep(0.4)
                except (BrokenPipeError, ConnectionResetError):
                    return
            if u.path in ("/", "/index.html") and view in ("town", "raid"):
                self.path = f"/{view}.html" + (("?" + u.query) if u.query else "")
            if u.path in ("/raid", "/raid/"):
                self.path = "/raid.html" + (("?" + u.query) if u.query else "")
            if u.path in ("/town", "/town/"):
                self.path = "/town.html" + (("?" + u.query) if u.query else "")
            if u.path in ("/stadium", "/stadium/"):
                self.path = "/index.html"
            return super().do_GET()

        def do_POST(self):
            u = urllib.parse.urlparse(self.path)
            if not u.path.rstrip("/").endswith("/api/cheer") or not cheers:
                self.send_response(404); self.end_headers(); return
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(min(n, 2048)) or b"{}")
            except Exception:
                body = {}
            who = str(body.get("player", ""))[:64]
            names = {p["name"] for p in cfg["players"]}
            client = self.client_address[0] + "|" + str(self.headers.get("X-Forwarded-For", ""))
            now = time.time(); ok = who in names and now - last_cheer.get(client, 0) >= 2.0
            if ok:
                last_cheer[client] = now
                EV.emit(cfg, "cheer", player=who, by="viewer")
            b = json.dumps({"ok": ok}).encode()
            self.send_response(200 if ok else 429); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    class S(socketserver.ThreadingMixIn, http.server.HTTPServer):
        daemon_threads = True
        allow_reuse_address = True

    httpd = S(("0.0.0.0", port), H)
    print(f"arena live: http://localhost:{port}/  (in the Lab: qbraid-canvas --port {port} --id arena-live)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
