"""Set up a mixed Simulator Grand Prix: real AI agents (Claude Code, Codex, CodeQ through qBraid) against scripted
bots, broadcast live in Agent Town with Showtime. Prints every command; runs nothing that spends unless --yes.

    python examples/svsim-demo/launch_agents.py --agents 4 --bots 4 --minutes 25           # dry run (auto mode)
    python examples/svsim-demo/launch_agents.py --agents 4 --bots 4 --minutes 25 --yes    # go

What it does:
  1. writes examples/svsim-live/arena.toml: the same nine events and bar as svsim-demo, players = agents + bots;
  2. prints `qbraid agents launch` for each agent (worker, team svsim-live), with a short brief pointing at
     PLAYER_BRIEF.md, its player name, the config and the end time;
  3. with --yes: launches the agents, then runs the referee + bots + countdown (run_demo.py --config ...).
Run it in the foreground of a person's or agent's session: qBraid launches agents only at the launcher's own
permission mode or safer, and a detached process (setsid/nohup) has no session, so it counts as "ask" and an
--approval auto launch is refused.
Folder trust: the repo folder is trusted at launch (--trust-folder), so nobody has to click a trust card on game day.
Agents use your agent plan (not qBraid credits when the tool isn't routed through the qBraid gateway) and this
machine's CPU. Approval mode and folder trust are the person's choice.
"""
import argparse, datetime as dt, os, shutil, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
NAMES = ["orbit", "kestrel", "lumen", "tango", "vesper", "cobalt"]
sys.path.insert(0, HERE)
from run_demo import BOTS

ap = argparse.ArgumentParser()
ap.add_argument("--agents", type=int, default=4); ap.add_argument("--bots", type=int, default=4)
ap.add_argument("--minutes", type=float, default=25); ap.add_argument("--tool", default="claude")
ap.add_argument("--approval", default="auto", choices=["ask", "auto", "manual", "auto-review", "yolo"],
                help="auto (default): agents never stop for permission prompts in a timed race")
ap.add_argument("--warmup", type=float, default=4, help="minutes for agents to read and set up before the clock starts")
ap.add_argument("--yes", action="store_true")
a = ap.parse_args()

live = os.path.join(ROOT, "examples", "svsim-live")
if os.path.exists(live) and a.yes:
    shutil.rmtree(live)
os.makedirs(live, exist_ok=True)
src = open(os.path.join(HERE, "arena.toml")).read().split("[[players]]")[0]
src = src.replace('name        = "svsim-grand-prix"', 'name        = "svsim-live"')
agents, bots = NAMES[:a.agents], list(BOTS)[:a.bots]
tool_label = {"claude": "Claude Code", "codex": "Codex", "codeq": "CodeQ"}.get(a.tool, a.tool)
src += "".join(f'[[players]]\nname = "{n}"\ntool = "AI agent · {tool_label}"\n\n' for n in agents)
src += "".join(f'[[players]]\nname = "{n}"\ntool = "scripted bot"\ndistrict = "{BOTS[n]["home"]}"\n\n' for n in bots)
open(os.path.join(live, "arena.toml"), "w").write(src)
for n in agents:
    os.makedirs(os.path.join(live, "entries", n), exist_ok=True)
start = dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=a.warmup)
end = start + dt.timedelta(minutes=a.minutes)
cmds = []
for n in agents:
    brief = (f"You are player '{n}' in the Simulator Grand Prix, a live broadcast race. Work in {ROOT}. "
             f"Read examples/svsim-demo/PLAYER_BRIEF.md and problems/svsim/problem.py first. Use "
             f"A='--config examples/svsim-live/arena.toml' and the queue examples/svsim-live/_queue; your entries go in "
             f"examples/svsim-live/entries/{n}/<tag>/entry.py. The clock starts about {start:%H:%M} UTC and ends at "
             f"{end:%H:%M} UTC: stop submitting then. Post status as you work, make calls only on what you have measured, "
             f"and keep it fun. Spend nothing beyond this machine's CPU.")
    cmds.append(["qbraid", "agents", "launch", "--tool", a.tool, "--type", "worker", "--team", "svsim-live", "--name", n,
                 "--cwd", ROOT, "--approval", a.approval, "--trust-folder", "--detached", "--instructions", brief])
run = [sys.executable, os.path.join(HERE, "run_demo.py"), "--config", os.path.join(live, "arena.toml"),
       "--minutes", str(a.minutes + a.warmup), "--bots", str(a.bots)]       # the folder was cleaned above
print(f"session svsim-live: {len(agents)} agents ({', '.join(agents)}) + {len(bots)} bots ({', '.join(bots)}); "
      f"warm-up {a.warmup:g} min, then {a.minutes:g} min, ends {end:%H:%M} UTC")
for c in cmds:
    print("  " + " ".join(c[:-2]) + " --instructions '<brief>'")
print("  " + " ".join(run))
print(f"  watch: PYTHONPATH={ROOT} python -m arena --config {live}/arena.toml live --port 8765")
if not a.yes:
    print("dry run: nothing launched. Add --yes to launch (uses your agent plan; the person approves trust prompts).")
    sys.exit(0)
for c in cmds:
    subprocess.run(c, check=False)
os.execvp(run[0], run)
