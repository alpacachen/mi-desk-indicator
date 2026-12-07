import argparse
from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shlex
import sqlite3
import sys
import time


RUNTIME = Path.home() / "Library/Application Support/Mi Desk Indicator"
DATABASE = RUNTIME / "agent-events.sqlite3"
EXPIRY_SECONDS = 3600
SIGNALS = {
    "working": ("working", None),
    "waiting": ("waiting", None),
    "idle": ("done", "success"),
    "failed": ("done", "failure"),
    "interrupted": ("done", "interruption"),
}
HOOK_EVENTS = {
    "UserPromptSubmit": "working",
    "PostToolUse": "working",
    "PermissionRequest": "waiting",
    "Stop": "idle",
    "StopFailure": "failed",
    "Interrupt": "idle",
    "SessionEnd": "idle",
}
PROVIDER_EVENTS = {
    "codex": ("UserPromptSubmit", "PostToolUse", "PermissionRequest", "Stop", "Interrupt", "SessionEnd"),
    "claude": ("UserPromptSubmit", "PostToolUse", "PermissionRequest", "Stop", "StopFailure", "SessionEnd"),
}


def preferences():
    try:
        values = json.loads((RUNTIME / "preferences.json").read_text())
    except FileNotFoundError:
        values = {}
    if not isinstance(values, dict):
        raise ValueError("状态来源设置格式无效")
    return {name: values.get(name, True) is True for name in ("orca", "hooks")}


def report(provider, session, signal):
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", provider):
        raise ValueError("Invalid provider")
    if not isinstance(session, str) or not 1 <= len(session) <= 512:
        raise ValueError("Invalid session")
    if signal not in SIGNALS and signal != "clear":
        raise ValueError("Invalid signal")
    session_key = sha256(session.encode()).hexdigest()
    refreshed = time.time()
    RUNTIME.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(DATABASE, timeout=0.8)) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS events (provider TEXT, session TEXT, signal TEXT NOT NULL, "
            "updated REAL NOT NULL, PRIMARY KEY (provider, session))"
        )
        db.execute("DELETE FROM events WHERE updated < ?", (refreshed - EXPIRY_SECONDS,))
        if signal == "clear":
            db.execute("DELETE FROM events WHERE provider = ? AND session = ?", (provider, session_key))
        else:
            db.execute(
                "INSERT INTO events VALUES (?, ?, ?, ?) ON CONFLICT (provider, session) DO UPDATE "
                "SET signal = excluded.signal, updated = excluded.updated WHERE excluded.updated >= events.updated",
                (provider, session_key, signal, refreshed),
            )


def read_events():
    if not DATABASE.exists():
        return [], {}
    agents = []
    providers = Counter()
    with closing(sqlite3.connect(f"{DATABASE.as_uri()}?mode=ro", uri=True, timeout=0.8)) as db:
        for provider, signal in db.execute(
            "SELECT provider, signal FROM events WHERE updated >= ?", (time.time() - EXPIRY_SECONDS,)
        ):
            state, outcome = SIGNALS[signal]
            agents.append({"state": state, "mainAgent": {"outcome": outcome}})
            providers[provider] += 1
    return agents, dict(providers)


def hook(provider):
    packet = json.loads(sys.stdin.buffer.read(2_000_001))
    event = packet.get("hook_event_name")
    if provider == "codex" and event == "Stop":
        print("{}")
    # Orca already reports agents launched in its managed sessions.
    if any(os.environ.get(key) for key in ("ORCA_AGENT_SESSION_ID", "ORCA_TERMINAL_HANDLE")) and preferences()["orca"]:
        return
    if event in PROVIDER_EVENTS[provider]:
        report(provider, packet["session_id"], HOOK_EVENTS[event])


def snippet(provider):
    command = shlex.join([sys.executable, str(Path(__file__).resolve()), "hook", provider])
    handler = {"hooks": [{"type": "command", "command": command, "timeout": 3}]}
    return json.dumps({"hooks": {event: [handler] for event in PROVIDER_EVENTS[provider]}}, indent=2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("hook", "snippet"):
        command = commands.add_parser(name)
        command.add_argument("provider", choices=PROVIDER_EVENTS)
    direct = commands.add_parser("report")
    direct.add_argument("provider")
    direct.add_argument("session")
    direct.add_argument("signal", choices=(*SIGNALS, "clear"))
    args = parser.parse_args()
    if args.command == "hook":
        try:
            hook(args.provider)
        except (OSError, ValueError, AttributeError, KeyError, sqlite3.Error):
            # Reporting a light must never block the agent's actual work.
            pass
    elif args.command == "snippet":
        print(snippet(args.provider))
    else:
        report(args.provider, args.session, args.signal)
