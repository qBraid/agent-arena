"""`python -m arena live`: serve the match view (2D Agent Town by default, or the 3D stadium) and stream the arena's events.jsonl to it.

    python -m arena live --port 8765            # live: the view follows events as they are written
    qbraid-canvas --port 8765 --id arena-live   # show it in the Lab's Agent Canvas

Endpoints: /            the view: town.html (2D Agent Town) or, with --view stadium, index.html + app.js (3D, on hold)
           /stadium     the 3D stadium, whichever view is the default
           /api/state   config summary, per-event field scenes, every event so far
           /api/events  Server-Sent Events: new lines of events.jsonl as they are appended
Read-only: the server never writes to the arena and never runs entry code.
"""
from __future__ import annotations
import http.server, json, os, socketserver, threading, time, urllib.parse
from .. import events as EV
from ..core import standings
from ..problem import load_problem
from .. import game as GM

HERE = os.path.dirname(os.path.abspath(__file__))


def state(cfg: dict) -> dict:
    pr = load_problem(os.path.join(cfg["_root"], cfg["arena"]["problem"]))
    scenes = {}
    for ev in cfg["events"]:
        try:
            scenes[ev["key"]] = pr.scene(ev)
        except Exception as e:                      # a broken scene must not break the broadcast
            scenes[ev["key"]] = {"type": "skyline", "error": str(e)}
    history, game_standings = GM.annotate(cfg, EV.read(cfg))
    return {"mode": "live", "arena": cfg["arena"]["name"], "season": cfg["arena"].get("season", 1),
            "title": cfg["arena"].get("description", ""), "simulated": bool(cfg["arena"].get("simulated")),
            "players": [{"name": p["name"], "tool": p.get("tool", ""), "model": p.get("model", ""),
                         "district": p.get("district")} for p in cfg["players"]],
            "events": [{"key": e["key"], "name": e["name"], "better": e["better"], "bar": e.get("bar", ""),
                        "district": e.get("district", "main"), "hardware": e.get("hardware")} for e in cfg["events"]],
            "districts": cfg.get("districts", []),
            "season_score": cfg["scoring"].get("season_score", []), "hidden": cfg["close"].get("hidden", []),
            "scenes": scenes, "history": history, "standings": standings(cfg),
            "game": GM.describe(GM.rulebook(cfg)), "game_standings": game_standings}


def serve(cfg: dict, port: int = 8765, replay: bool = False, speed: float = 60.0, view: str = "town"):
    epath = EV.path(cfg)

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
                gm, fed = GM.Game(cfg), 0              # annotate new lines with their game actions, same engine as /api/state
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
                            if i >= start:
                                out = json.dumps(dict(ev, game=acts) if acts else ev, separators=(",", ":"))
                                self.wfile.write(f"id: {i}\ndata: {out}\n\n".encode())
                        fed = len(lines)
                        n = max(n, len(lines)); start = max(start, n)
                        if time.time() - last_ping > 15:
                            self.wfile.write(b": ping\n\n"); last_ping = time.time()
                        self.wfile.flush(); time.sleep(0.4)
                except (BrokenPipeError, ConnectionResetError):
                    return
            if u.path in ("/", "/index.html") and view == "town":
                self.path = "/town.html" + (("?" + u.query) if u.query else "")
            if u.path in ("/stadium", "/stadium/"):
                self.path = "/index.html"
            return super().do_GET()

    class S(socketserver.ThreadingMixIn, http.server.HTTPServer):
        daemon_threads = True
        allow_reuse_address = True

    httpd = S(("0.0.0.0", port), H)
    print(f"arena live: http://localhost:{port}/  (in the Lab: qbraid-canvas --port {port} --id arena-live)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
