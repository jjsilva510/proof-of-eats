#!/usr/bin/env python3
"""GrubSeal concurrent-edit coordination: per-file edit locks + audit ledger.

Multiple Hermes sessions/agents share this clone. Before editing a guarded file
(index.html) a session must ACQUIRE its lock; the git pre-commit hook refuses to
commit a guarded file unless the committing session holds that lock.

Usage (once per session):
  export GRUBSEAL_HOLDER=<your-session-id>
  python3 deploy/coord.py acquire index.html
  ... edit, verify, commit, push ...
  python3 deploy/coord.py release index.html
  python3 deploy/coord.py status

Locks live in app/.coord/ (gitignored). Stale locks (past TTL) can be taken over.
Every acquire/renew/release/takeover is appended to .coord/ledger.log for audit.
"""
import argparse
import getpass
import json
import os
import socket
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # app/
COORD = os.path.join(ROOT, ".coord")
DEFAULT_TTL = 900


def holder_default():
    return os.environ.get("GRUBSEAL_HOLDER") or f"{getpass.getuser()}@{socket.gethostname()}:{os.getpid()}"


def lockpath(f):
    return os.path.join(COORD, f.replace("/", "_") + ".lock.json")


def ledger(msg):
    os.makedirs(COORD, exist_ok=True)
    with open(os.path.join(COORD, "ledger.log"), "a") as fh:
        fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {msg}\n")


def read(f):
    try:
        with open(lockpath(f)) as fh:
            return json.load(fh)
    except Exception:
        return None


def stale(l):
    return l is None or time.time() > l.get("acquired", 0) + l.get("ttl", DEFAULT_TTL)


def acquire(f, holder, ttl):
    os.makedirs(COORD, exist_ok=True)
    cur = read(f)
    if cur and not stale(cur):
        if cur["holder"] == holder:
            cur["acquired"] = time.time()
            cur["ttl"] = ttl
            with open(lockpath(f), "w") as fh:
                json.dump(cur, fh)
            ledger(f"renew {f} holder={holder}")
            print(f"renewed {f} holder={holder} ttl={ttl}s")
            return 0
        left = int(cur["acquired"] + cur["ttl"] - time.time())
        print(f"BUSY {f} held by {cur['holder']} (expires in {left}s). Wait, or ask them to release.")
        return 2
    if cur and stale(cur):
        os.replace(lockpath(f), lockpath(f) + ".stale")
        ledger(f"takeover-stale {f} old={cur['holder']} new={holder}")
    rec = {"file": f, "holder": holder, "pid": os.getpid(), "acquired": time.time(), "ttl": ttl}
    try:
        fd = os.open(lockpath(f), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        print(f"BUSY {f} (race lost). Retry or wait.")
        return 2
    with os.fdopen(fd, "w") as fh:
        json.dump(rec, fh)
    ledger(f"acquire {f} holder={holder} ttl={ttl}")
    print(f"acquired {f} holder={holder} ttl={ttl}s")
    return 0


def release(f, holder):
    cur = read(f)
    if not cur:
        print(f"free {f}")
        return 0
    if cur["holder"] != holder:
        print(f"NOT YOURS {f} held by {cur['holder']}")
        return 2
    os.remove(lockpath(f))
    ledger(f"release {f} holder={holder}")
    print(f"released {f}")
    return 0


def status():
    os.makedirs(COORD, exist_ok=True)
    found = False
    for fn in sorted(os.listdir(COORD)):
        if fn.endswith(".lock.json"):
            with open(os.path.join(COORD, fn)) as fh:
                l = json.load(fh)
            st = "STALE" if stale(l) else "held"
            print(f"{l['file']}: {st} by {l['holder']} (ttl {l['ttl']}s, age {int(time.time() - l['acquired'])}s)")
            found = True
    if not found:
        print("no active locks")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("acquire")
    a.add_argument("file")
    a.add_argument("--holder", default=holder_default())
    a.add_argument("--ttl", type=int, default=DEFAULT_TTL)
    r = sub.add_parser("release")
    r.add_argument("file")
    r.add_argument("--holder", default=holder_default())
    sub.add_parser("status")
    args = ap.parse_args()
    if args.cmd == "acquire":
        sys.exit(acquire(args.file, args.holder, args.ttl))
    if args.cmd == "release":
        sys.exit(release(args.file, args.holder))
    sys.exit(status())


if __name__ == "__main__":
    main()
