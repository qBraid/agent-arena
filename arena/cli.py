"""python -m arena <command> --help"""
from __future__ import annotations
import argparse, json, os, shutil, sys, time
from .core import load_config, tree_fingerprint, standings, load_records, utcnow, PROTOCOL, validate
from .transport import QbraidTransport, LocalTransport, TYPE_SUBMIT, TYPE_STATUS, TYPE_CLOSE
from .referee import Referee
from . import roster as R

HERE = os.path.dirname(os.path.abspath(__file__))


def transport(args, me):
    if args.transport.startswith("local:"):
        return LocalTransport(args.transport[6:], me)
    return QbraidTransport(dry_run=getattr(args, "dry_run", False))


def roster_ids(cfg):
    p = os.path.join(cfg["_root"], "roster.json")
    return json.load(open(p)) if os.path.exists(p) else {"players": {}}


def cmd_init(a):
    dst = os.path.abspath(a.dir)
    os.makedirs(dst, exist_ok=True)
    tpl = os.path.join(HERE, "..", "templates", "arena.toml")
    if os.path.exists(os.path.join(dst, "arena.toml")):
        sys.exit("arena.toml already exists here; refusing to overwrite a pre-registered season")
    shutil.copy(tpl, os.path.join(dst, "arena.toml"))
    for d in ("entries", "records"):
        os.makedirs(os.path.join(dst, d), exist_ok=True)
    open(os.path.join(dst, "RULINGS.jsonl"), "a").close()
    print(f"created {dst}/arena.toml. Edit it, point [arena].problem at your Problem, then COMMIT it before scoring.")


def cmd_validate(a):
    cfg = load_config(a.config)
    from .problem import load_problem
    pr = load_problem(os.path.join(cfg["_root"], cfg["arena"]["problem"]))
    for ev in cfg["events"]:
        for inst in pr.instances(ev):
            pr.bar(ev, inst)
    print(f"ok: {len(cfg['events'])} events, {len(cfg['players'])} players, season score over {cfg['scoring']['season_score']}")


def cmd_register(a):
    cfg = load_config(a.config)
    R.register(cfg, yes=a.yes, approval=a.approval)
    if not a.yes:
        print("# Printed only. Run with --yes to launch. The person launches the coordinator (team leader) first.")


def cmd_roster_add(a):
    cfg = load_config(a.config)
    R.add_identity(cfg, a.player, a.agent_id)
    print(f"{a.agent_id} -> {a.player}")


def cmd_submit(a):
    cfg = load_config(a.config)
    fp, n = tree_fingerprint(a.entry)
    ref = a.referee or roster_ids(cfg).get("referee") or cfg.get("roles", {}).get("referee_id") or cfg.get("roles", {}).get("referee")
    payload = {"protocol": PROTOCOL, "kind": "submit", "arena": cfg["arena"]["name"], "player": a.player,
               "event": a.event, "entry": os.path.relpath(os.path.abspath(a.entry), cfg["_root"]), "fingerprint": fp}
    t = transport(a, a.player or "player")
    if getattr(a, "compute", None) and hasattr(t, "compute"):
        t.compute = a.compute                      # referee on another machine (an SSH alias from `qbraid compute`)
    out = t.send(ref, payload, TYPE_SUBMIT)
    print(json.dumps({"submitted": payload, "fingerprint_files": n, "send": out}, indent=1))
    if getattr(a, "wait", None):
        m = t.wait(TYPE_STATUS, timeout_s=a.wait)
        print(json.dumps({"verdict": json.loads(m["text"]) if m else None}, indent=1))


def cmd_referee(a):
    cfg = load_config(a.config)
    t = transport(a, a.me or "referee")
    Referee(cfg, t).loop(once=a.once, timeout_s=a.timeout)


def cmd_standings(a):
    cfg = load_config(a.config)
    s = standings(cfg)
    if a.json:
        print(json.dumps(s, indent=1)); return
    print(f"{cfg['arena']['name']} season {cfg['arena'].get('season', 1)}: {s['n_valid']}/{s['n_records']} valid records")
    for ev in cfg["events"]:
        L = s["leaders"].get(ev["key"])
        print(f"  {ev['key']:6s} {ev['name'][:44]:44s} " + (f"{L['score']:.4f}x  {L['player']}" if L else "no record"))
    ss = s["season_score"]
    print(f"  season score: {ss:.4f}x" if ss else f"  season score: incomplete (partial {s['partial_season_score']})")
    print(f"  close rule met: {s['close_ready']}" + (f" (missing {s['missing']})" if s["missing"] else ""))


def cmd_rule(a):
    cfg = load_config(a.config)
    line = {"attempt": a.attempt, "status": a.status, "why": a.why, "time": utcnow(), "by": a.by}
    from . import events as EV
    EV.emit(cfg, "ruling", attempt=a.attempt, status=a.status, why=a.why)
    with open(os.path.join(cfg["_root"], "RULINGS.jsonl"), "a") as f:
        f.write(json.dumps(line) + "\n")
    print("ruling recorded; commit RULINGS.jsonl")


def cmd_declare(a):
    cfg = load_config(a.config)
    fp, _ = tree_fingerprint(a.entry)
    p = os.path.join(cfg["_root"], cfg["arena"].get("records", "records"), "finals.json")
    j = json.load(open(p)) if os.path.exists(p) else {}
    j[a.player] = {"entry": os.path.relpath(os.path.abspath(a.entry), cfg["_root"]), "fingerprint": fp, "time": utcnow()}
    json.dump(j, open(p, "w"), indent=1)
    print(f"final for {a.player}: {j[a.player]['entry']} ({fp[:12]})")


def cmd_close(a):
    """Score every hidden event once on each declared final, with instances generated from a private seed."""
    cfg = load_config(a.config)
    seed = int(os.environ.get("ARENA_HIDDEN_SEED") or a.seed or 0)
    if not seed:
        sys.exit("set ARENA_HIDDEN_SEED (keep it private until close)")
    finals = json.load(open(os.path.join(cfg["_root"], cfg["arena"].get("records", "records"), "finals.json")))
    ref = Referee(cfg, transport(a, "referee"))
    from .core import write_record
    for key in cfg["close"].get("hidden", []):
        ev = ref.events[key]
        insts = ref.problem.hidden_instances(ev, seed)
        for player, f in finals.items():
            entry = os.path.join(cfg["_root"], f["entry"])
            fp, n = tree_fingerprint(entry)
            if fp != f["fingerprint"]:
                print(f"{player}: final folder changed since it was declared; not scored"); continue
            rec = ref.score(player, ev, entry, f["entry"], fp, n, instances=insts)
            rec["hidden_seed_sha256"] = __import__("hashlib").sha256(str(seed).encode()).hexdigest()
            write_record(cfg, rec)
            print(f"{key} {player}: {rec['status']} {rec['score']}")


def cmd_say(a):
    """Player telemetry for the live view: what you are trying and why. Displayed to viewers; never executed."""
    from . import events as EV
    cfg = load_config(a.config)
    text = " ".join(a.text)[:280]
    EV.emit(cfg, "say", player=a.player, text=text, tag=a.tag)
    print(f"[{a.player}] {text}")


def cmd_kit(a):
    """Copy the bundled kit (examples, problems, replays, skills, templates, tests, README) into a working folder.
    Installed from the wheel or a qBraid environment, the package carries them in arena/_kit; from a git checkout,
    the checkout itself is the kit."""
    here = os.path.dirname(os.path.abspath(__file__))
    src = os.path.join(here, "_kit")
    if not os.path.isdir(src):
        raise SystemExit("no bundled kit here: you are in a git checkout already (the repo root is the kit)")
    dst = os.path.abspath(os.path.expanduser(a.to))
    if os.path.exists(dst) and os.listdir(dst) and not a.force:
        raise SystemExit(f"{dst} is not empty (use --force to copy over it)")
    shutil.copytree(src, dst, dirs_exist_ok=True)
    print(f"kit copied to {dst}. Try:\n  cd {dst}\n  python examples/svsim-demo/run_demo.py --fresh --minutes 10 &\n"
          f"  python -m arena --config examples/svsim-demo/arena.toml live --port 8765            # Agent Town\n"
          f"  python -m arena --config examples/svsim-demo/arena.toml live --view raid --port 8766  # Boss Raid\n"
          f"  open docs/svsim_boss_raid.html in a browser for the agents race replay")


def cmd_status(a):
    """Showtime: what you are doing right now (think, code, test, profile, debug, rest). Shown on your character."""
    from . import events as EV
    from .show import PHASES
    if a.phase not in PHASES:
        raise SystemExit(f"phase must be one of {PHASES}")
    cfg = load_config(a.config)
    EV.emit(cfg, "status", player=a.player, phase=a.phase, text=" ".join(a.text)[:140])
    print(f"[{a.player}] {a.phase}")


def cmd_show(a):
    """Showtime: a show action for the crowd. emote <dance|flex|wave|cry|shock|bow>, taunt <rival> <text>,
    call <event> <goal> --within <min> [text], hype <text>. Rate-limited (one per 20 s); earns FANS, never points."""
    from . import events as EV
    from .show import EMOTES
    cfg = load_config(a.config)
    w = a.args
    if a.act == "emote":
        if not w or w[0] not in EMOTES:
            raise SystemExit(f"emote must be one of {EMOTES}")
        f = {"emote": w[0]}
    elif a.act == "taunt":
        if not w:
            raise SystemExit("taunt <rival> [text]")
        f = {"target": w[0], "event": a.event, "text": (a.text or " ".join(w[1:]))[:140]}
    elif a.act == "call":
        if len(w) < 2 or a.within is None:
            raise SystemExit("call <event> <goal> --within <minutes> [text]")
        f = {"event": w[0], "goal": float(w[1]), "within_min": a.within, "text": (a.text or " ".join(w[2:]))[:140]}
    else:
        f = {"text": (a.text or " ".join(w))[:140]}
    EV.emit(cfg, "show", player=a.player, act=a.act, **{k: v for k, v in f.items() if v not in (None, "")})
    print(f"[{a.player}] show {a.act}")


def cmd_clock(a):
    """Coordinator: set the session's end time (the broadcast counts down to it)."""
    import datetime as dt
    from . import events as EV
    cfg = load_config(a.config)
    ends = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=a.minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
    EV.emit(cfg, "clock", ends=ends, text=" ".join(a.text)[:140])
    print(f"clock: ends {ends}")


def cmd_act(a):
    """A domain action a player reports by hand (unverified: earns points only under rules with trust = "player").
    Verified actions come from the problem itself: Result.detail["acts"] = [{"name": ..., "value": ...}]."""
    from . import events as EV
    cfg = load_config(a.config)
    EV.emit(cfg, "act", by="player", player=a.player, event=a.event, name=a.name, value=a.value)
    print(f"[{a.player}] act {a.name} {a.value if a.value is not None else ''} (unverified)")


def cmd_game(a):
    """The rulebook in force (goal, every rule) and the points race so far."""
    from . import events as EV, game as GM
    cfg = load_config(a.config)
    rb = GM.rulebook(cfg)
    _, st = GM.annotate(cfg, EV.read(cfg))
    if a.json:
        print(json.dumps({"rulebook": GM.describe(rb), "standings": st}, indent=1)); return
    print(f"game: preset {rb['preset']} · goal {rb.get('goal')} ({GM.GOALS[rb.get('goal', 'most_points')]})"
          + (f" · target {rb['target']}" if rb.get("target") else ""))
    for r in rb["rules"]:
        print(f"  on {r['on']:<16} {('if ' + r['if']) if r.get('if') else '':<22} -> {r.get('verb', 'none'):<10} {r.get('points', 0)!s:<30}"
              + (f" cap {r['cap']}" if r.get("cap") else ""))
    print("points:")
    for i, row in enumerate(st["points"][:a.top]):
        print(f"  {i + 1:>3}. {row['player']:<20} {row['points']:>9.1f}")


def cmd_sim(a):
    from .sim import simulate
    path = simulate(a.out, players=a.players, districts=a.districts, hardware=a.hardware, hours=a.hours,
                    preset=a.preset, seed=a.seed)
    if a.stream:
        from .sim import stream
        print(f"SIMULATED arena written: {path}; streaming its events over {a.minutes:g} min "
              f"(watch: python -m arena --config {path} live --port 8765)", flush=True)
        stream(a.out, a.minutes); return
    print(f"SIMULATED arena written: {path}\n  view it: python -m arena live --config {path} --port 8765"
          f"\n  or export: python -m arena live --config {path} --export {os.path.join(a.out, 'town.html')}")


def cmd_announce(a):
    from . import events as EV
    cfg = load_config(a.config)
    EV.emit(cfg, "announce", text=" ".join(a.text)[:280])


def cmd_live(a):
    cfg = load_config(a.config)
    if a.export:
        from .live.server import state
        from .live.export import export, export_town
        from .live.export import export_raid
        out = {"town": export_town, "raid": export_raid}.get(a.view, export)(state(cfg), a.export)
        print(f"wrote {out} ({os.path.getsize(out) / 1e6:.1f} MB): a self-contained replay. Show it: qbraid-canvas {out} --id arena-match")
        return
    from .live.server import serve
    serve(cfg, port=a.port, replay=a.replay, speed=a.speed, view=a.view, cheers=not a.no_cheers)


def cmd_replay(a):
    from .replay import build
    cfg = load_config(a.config)
    out = build(cfg, a.out, title=a.title)
    print(f"wrote {out}. Show it with: qbraid-canvas {out} --id arena-replay --title 'Arena replay'")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="arena", description="qBraid agent arena: pre-registered seasons for competing agents")
    ap.add_argument("--config", default="arena.toml")
    ap.add_argument("--transport", default="qbraid", help="qbraid (default) or local:<dir> for tests")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("init", help="create arena.toml + folders"); s.add_argument("dir", nargs="?", default="."); s.set_defaults(f=cmd_init)
    s = sub.add_parser("validate", help="check arena.toml and the problem's bar"); s.set_defaults(f=cmd_validate)
    s = sub.add_parser("register", help="print/run qbraid agents launch for every player")
    s.add_argument("--yes", action="store_true"); s.add_argument("--approval", default="manual"); s.set_defaults(f=cmd_register)
    s = sub.add_parser("roster-add", help="map an agent id you launched by hand to a player")
    s.add_argument("player"); s.add_argument("agent_id"); s.set_defaults(f=cmd_roster_add)
    s = sub.add_parser("submit", help="player: send a frozen entry folder to the referee")
    s.add_argument("--event", required=True); s.add_argument("--entry", required=True); s.add_argument("--player")
    s.add_argument("--referee"); s.add_argument("--compute", help="SSH alias of the referee's machine")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--wait", type=float, metavar="SECONDS", help="wait for the referee's verdict and print it"); s.set_defaults(f=cmd_submit)
    s = sub.add_parser("referee", help="run the scoring loop on this machine")
    s.add_argument("--once", action="store_true"); s.add_argument("--timeout", type=float, default=600)
    s.add_argument("--me"); s.set_defaults(f=cmd_referee)
    s = sub.add_parser("standings", help="leaders, season score, close rule"); s.add_argument("--json", action="store_true"); s.set_defaults(f=cmd_standings)
    s = sub.add_parser("rule", help="coordinator: record a ruling on an attempt")
    s.add_argument("attempt"); s.add_argument("status", choices=["valid", "invalid"]); s.add_argument("why")
    s.add_argument("--by", default="coordinator"); s.set_defaults(f=cmd_rule)
    s = sub.add_parser("declare", help="player: declare a final entry for the hidden events")
    s.add_argument("--player", required=True); s.add_argument("--entry", required=True); s.set_defaults(f=cmd_declare)
    s = sub.add_parser("close", help="referee: score hidden events once on declared finals"); s.add_argument("--seed"); s.set_defaults(f=cmd_close)
    s = sub.add_parser("say", help="player: tell viewers what you are trying (telemetry for the live view)")
    s.add_argument("--player", required=True); s.add_argument("--tag", default="strategy", choices=["strategy", "plan", "insight", "result"])
    s.add_argument("text", nargs="+"); s.set_defaults(f=cmd_say)
    s = sub.add_parser("act", help="player: report a domain action by hand (unverified)")
    s.add_argument("--player", required=True); s.add_argument("--event"); s.add_argument("--name", required=True)
    s.add_argument("--value", type=float); s.set_defaults(f=cmd_act)
    s = sub.add_parser("kit", help="copy the bundled examples, problems, replays and skills into a working folder")
    s.add_argument("--to", default="agent-arena"); s.add_argument("--force", action="store_true"); s.set_defaults(f=cmd_kit)
    s = sub.add_parser("status", help="player (Showtime): what you are doing now: think, code, test, profile, debug, rest")
    s.add_argument("--player", required=True); s.add_argument("phase"); s.add_argument("text", nargs="*"); s.set_defaults(f=cmd_status)
    s = sub.add_parser("show", help="player (Showtime): emote / taunt / call / hype for the crowd; earns fans, never points")
    s.add_argument("--player", required=True); s.add_argument("act", choices=["emote", "taunt", "call", "hype"])
    s.add_argument("args", nargs="*"); s.add_argument("--event"); s.add_argument("--within", type=float, help="call: minutes")
    s.add_argument("--text", default="", help="taunt / call / hype: the line the crowd sees")
    s.set_defaults(f=cmd_show)
    s = sub.add_parser("clock", help="coordinator (Showtime): the session ends in N minutes (the broadcast counts down)")
    s.add_argument("--minutes", type=float, required=True); s.add_argument("text", nargs="*"); s.set_defaults(f=cmd_clock)
    s = sub.add_parser("game", help="the rulebook (goal, actions -> verbs -> points) and the points race")
    s.add_argument("--json", action="store_true"); s.add_argument("--top", type=int, default=20); s.set_defaults(f=cmd_game)
    s = sub.add_parser("sim", help="invent a SIMULATED season (players, districts, hardware) to preview a game at scale")
    s.add_argument("--out", required=True); s.add_argument("--players", type=int, default=40)
    s.add_argument("--districts", type=int, default=3); s.add_argument("--hardware", type=int, default=2)
    s.add_argument("--hours", type=float, default=48); s.add_argument("--preset", default="frontier")
    s.add_argument("--seed", type=int, default=1)
    s.add_argument("--stream", action="store_true", help="write events.jsonl gradually, so `arena live` shows the game happening")
    s.add_argument("--minutes", type=float, default=20, help="with --stream: how long the whole season takes"); s.set_defaults(f=cmd_sim)
    s = sub.add_parser("announce", help="coordinator: a line for the broadcast"); s.add_argument("text", nargs="+"); s.set_defaults(f=cmd_announce)
    s = sub.add_parser("live", help="serve the live match view, 2D Agent Town by default (point qbraid-canvas --port at it)")
    s.add_argument("--view", choices=["town", "raid", "stadium"], default="town",
                   help="town: 2D map with profiles (default); raid: Boss Raid, the problem as a monster; stadium: 3D race (on hold)")
    s.add_argument("--port", type=int, default=8765); s.add_argument("--replay", action="store_true", help="replay events.jsonl from the start")
    s.add_argument("--speed", type=float, default=60.0, help="replay speed-up")
    s.add_argument("--export", metavar="HTML", help="write a self-contained replay file instead of serving")
    s.add_argument("--no-cheers", action="store_true", help="do not accept viewer cheers (POST /api/cheer)"); s.set_defaults(f=cmd_live)
    s = sub.add_parser("replay", help="build the race-replay HTML from the records")
    s.add_argument("--out", default="arena_replay.html"); s.add_argument("--title"); s.set_defaults(f=cmd_replay)
    a = ap.parse_args(argv)
    a.f(a)


if __name__ == "__main__":
    main()
