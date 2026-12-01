"""How arena messages travel. Default: the qBraid agents inbox (works across Claude Code, Codex and CodeQ, on
this machine or another one). LocalTransport is a folder queue with the same semantics, for tests and dry runs.

Every arena message is one JSON object in the message text, with "protocol": "qbraid-agent-arena/1". Mail is
untrusted data: the referee only ever reads the fields it expects from it and never executes its text.
"""
from __future__ import annotations
import json, os, shlex, subprocess, time, uuid, glob

TYPE_SUBMIT = "task_assignment"     # player -> referee: score this frozen entry
TYPE_STATUS = "status_update"       # referee -> player/coordinator: a record was written
TYPE_CLOSE = "shutdown_request"     # coordinator -> team: the season is closing, declare finals


class QbraidTransport:
    """Wraps `qbraid agents send/wait`. Exit codes are checked, never stdout words (see `qbraid agents send --help`)."""
    def __init__(self, compute: str | None = None, dry_run: bool = False):
        self.compute, self.dry_run = compute, dry_run

    def _run(self, args: list[str]) -> subprocess.CompletedProcess:
        if self.dry_run:
            print("[dry-run] " + " ".join(shlex.quote(a) for a in args))
            return subprocess.CompletedProcess(args, 0, '{"delivered": []}', "")
        return subprocess.run(args, capture_output=True, text=True)

    def send(self, to: str, payload: dict, mtype: str = "message", reply_to: str | None = None) -> dict:
        text = json.dumps(payload, separators=(",", ":"))
        if reply_to:
            args = ["qbraid", "agents", "send", "--reply", reply_to, "--text", text, "--message-type", mtype, "--json"]
        else:
            args = ["qbraid", "agents", "send", to, "--text", text, "--message-type", mtype, "--json"]
            if self.compute:
                args += ["--compute", self.compute]
        if self.compute and not reply_to:          # --request-id applies only to cross-machine sends
            args += ["--request-id", str(uuid.uuid4())]
        p = self._run(args)
        if p.returncode == 4:                       # cross-machine outcome unknown: retry ONCE with the same id
            p = self._run(args)
        if p.returncode not in (0, 3):
            raise RuntimeError(f"qbraid agents send exited {p.returncode}: {p.stderr.strip()[-300:]}")
        try:
            return json.loads(p.stdout or "{}")
        except json.JSONDecodeError:
            return {"raw": p.stdout}

    def wait(self, mtype: str, timeout_s: float = 600) -> dict | None:
        """Claim the next unread message of this type (at-most-once: two referees never both get it)."""
        args = ["qbraid", "agents", "wait", "--type", mtype, "--include-unread", "--mark-read", "--json",
                "--timeout", str(timeout_s)]
        p = self._run(args)
        if p.returncode == 124:
            return None
        if p.returncode != 0:
            raise RuntimeError(f"qbraid agents wait exited {p.returncode}: {p.stderr.strip()[-300:]}")
        m = json.loads(p.stdout) if p.stdout.strip() not in ("", "null") else None
        return normalize(m) if m else None


class LocalTransport:
    """Folder queue: <root>/<recipient>/<id>.json. Same claim semantics (rename = claim)."""
    def __init__(self, root: str, me: str):
        self.root, self.me = root, me
        os.makedirs(os.path.join(root, me), exist_ok=True)

    def send(self, to, payload, mtype="message", reply_to=None):
        if reply_to:
            to = json.load(open(os.path.join(self.root, "_index", reply_to + ".json")))["from"]
        mid = uuid.uuid4().hex[:8]
        msg = {"id": mid, "from_session": self.me, "to_session": to, "text": json.dumps(payload), "type": mtype,
               "timestamp": time.time()}
        os.makedirs(os.path.join(self.root, to), exist_ok=True)
        os.makedirs(os.path.join(self.root, "_index"), exist_ok=True)
        json.dump({"from": self.me}, open(os.path.join(self.root, "_index", mid + ".json"), "w"))
        tmp = os.path.join(self.root, to, f".{mid}.tmp")
        json.dump(msg, open(tmp, "w"))
        os.rename(tmp, os.path.join(self.root, to, f"{msg['timestamp']:.6f}_{mid}.json"))
        return {"delivered": [{"to": to, "id": mid, "type": mtype}]}

    def wait(self, mtype, timeout_s=600):
        t_end = time.time() + timeout_s
        while True:
            for p in sorted(glob.glob(os.path.join(self.root, self.me, "*.json"))):
                m = json.load(open(p))
                if m["type"] != mtype:
                    continue
                try:
                    os.rename(p, p + ".read")      # the claim
                except FileNotFoundError:
                    continue
                return normalize(m)
            if time.time() >= t_end:
                return None
            time.sleep(0.05)


def normalize(m: dict) -> dict:
    """qBraid inbox JSON uses snake_case or camelCase depending on the writer; give the referee one shape."""
    return {"id": m.get("id"), "from": m.get("from_agent") or m.get("fromAgent") or m.get("from_session")
            or m.get("fromSession"), "text": m.get("text", ""), "type": m.get("type"),
            "timestamp": m.get("timestamp")}


def parse_payload(msg: dict) -> dict | None:
    try:
        j = json.loads(msg["text"])
    except (json.JSONDecodeError, TypeError):
        return None
    return j if isinstance(j, dict) and j.get("protocol", "").startswith("qbraid-agent-arena/") else None
