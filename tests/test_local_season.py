"""End-to-end season over the LocalTransport (no network, no agents): run with `python -m pytest -q` or directly."""
import json, os, shutil, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def run(args, cwd, env=None):
    p = subprocess.run([sys.executable, "-m", "arena"] + args, cwd=cwd, capture_output=True, text=True,
                       env={**os.environ, "PYTHONPATH": ROOT, **(env or {})})
    assert p.returncode == 0, p.stderr + p.stdout
    return p.stdout


def test_season():
    tmp = tempfile.mkdtemp(prefix="arena-test-")
    try:
        ex = os.path.join(tmp, "ex"); q = os.path.join(tmp, "q")
        shutil.copytree(os.path.join(ROOT, "examples", "maxcut"), ex)
        with open(os.path.join(ex, "arena.toml")) as f:
            s = f.read().replace("../../problems/maxcut/problem.py", os.path.join(ROOT, "problems/maxcut/problem.py"))
        open(os.path.join(ex, "arena.toml"), "w").write(s)
        for player, src in (("alpha", "greedy"), ("beta", "random")):
            shutil.copytree(os.path.join(ROOT, "problems/maxcut/entries", src), os.path.join(ex, "entries", player, "v1"))
        T = ["--transport", f"local:{q}"]
        run(T + ["validate"], ex)
        for player in ("alpha", "beta"):
            for ev in ("E1", "E2"):
                run(T + ["submit", "--event", ev, "--entry", f"entries/{player}/v1", "--player", player, "--referee", "referee"], ex)
        # a tampered submission: wrong fingerprint must be rejected, an unregistered sender must be rejected
        from arena.transport import LocalTransport
        from arena.core import PROTOCOL
        LocalTransport(q, "alpha").send("referee", {"protocol": PROTOCOL, "kind": "submit", "event": "E1",
                                                    "entry": "entries/alpha/v1", "fingerprint": "0" * 64}, "task_assignment")
        LocalTransport(q, "mallory").send("referee", {"protocol": PROTOCOL, "kind": "submit", "event": "E1",
                                                      "entry": "entries/alpha/v1"}, "task_assignment")
        for _ in range(6):
            run(T + ["referee", "--once", "--timeout", "5"], ex)
        st = json.loads(run(T + ["standings", "--json"], ex))
        assert st["leaders"]["E1"]["player"] == "alpha" and st["leaders"]["E2"]["player"] == "alpha", st
        assert st["leaders"]["E1"]["score"] > 0.95                      # local search ~ the bar
        recs = [json.load(open(os.path.join(ex, "records", p, f))) for p in ("alpha", "beta")
                for f in os.listdir(os.path.join(ex, "records", p))]
        beta = [r for r in recs if r["player"] == "beta"]
        assert all(r["score"] < 0.95 for r in beta)                      # random cut loses to the bar
        # replies: alpha got 2 records + 1 rejection; mallory got a rejection
        inbox = lambda who: [json.load(open(os.path.join(q, who, f))) for f in os.listdir(os.path.join(q, who)) if f.endswith(".json")]
        kinds = sorted(json.loads(m["text"])["kind"] for m in inbox("alpha"))
        assert kinds == ["record", "record", "rejected"], kinds
        assert json.loads(inbox("mallory")[0]["text"])["kind"] == "rejected"
        # a ruling invalidates beta's E1 attempt; finals + hidden close
        a = [r for r in beta if r["event"] == "E1"][0]["attempt"]
        run(["rule", a, "invalid", "test ruling"], ex)
        run(["declare", "--player", "alpha", "--entry", "entries/alpha/v1"], ex)
        run(["declare", "--player", "beta", "--entry", "entries/beta/v1"], ex)
        out = run(T + ["close"], ex, env={"ARENA_HIDDEN_SEED": "4242"})
        assert "H alpha: valid" in out and "H beta: valid" in out, out
        st = json.loads(run(["standings", "--json"], ex))
        assert st["season_score"] and st["leaders"]["H"]["player"] == "alpha", st
        out = run(["replay", "--out", os.path.join(tmp, "replay.html")], ex)
        html = open(os.path.join(tmp, "replay.html")).read()
        assert '"seasons"' in html and "alpha" in html
        print("season ok:", {k: (v["player"], round(v["score"], 3)) for k, v in st["leaders"].items()},
              "season score", round(st["season_score"], 3))
        return tmp
    finally:
        pass


if __name__ == "__main__":
    print(test_season())
