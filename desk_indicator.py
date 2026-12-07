import argparse
import asyncio
from contextlib import suppress
import json
import os
import sqlite3
import subprocess
import sys
import time

from agent_events import DATABASE, RUNTIME, preferences, read_events
from band_config import FACES, band_lock


ORCA = "/Applications/Orca.app/Contents/Resources/bin/orca"


def indicator_state(agents):
    states = {agent["state"] for agent in agents}
    if not states <= {"working", "blocked", "waiting", "done"}:
        raise ValueError("Orca returned an unknown agent state")
    if states & {"waiting", "blocked"} or any(
        agent["state"] == "done"
        and (agent.get("mainAgent") or {}).get("outcome") in {"failure", "interruption"}
        for agent in agents
    ):
        return "attention"
    if "working" in states:
        return "working"
    return "idle"


def orca_agents():
    result = subprocess.run(
        [ORCA, "worktree", "ps", "--environment", "local", "--limit", "200", "--json"],
        capture_output=True,
        text=True,
        timeout=6,
        check=True,
    )
    reply = json.loads(result.stdout)
    if reply["ok"] is not True or reply["result"]["truncated"] is not False:
        raise ValueError("Orca did not return a complete local agent list")
    return [
        agent
        for workspace in reply["result"]["worktrees"]
        if workspace["hostId"] == "local"
        for agent in workspace["agents"]
    ]


def read_sources():
    settings = preferences()
    agents = []
    sources = {}
    available = False
    for name, read in (("orca", orca_agents), ("hooks", read_events)):
        if not settings[name]:
            sources[name] = {"state": "disabled"}
            continue
        try:
            if name == "orca":
                items, providers = read(), {}
            else:
                items, providers = read()
            state = indicator_state(items)
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, sqlite3.Error):
            sources[name] = {"state": "unavailable"}
            continue
        agents.extend(items)
        ready = name == "orca" or DATABASE.exists()
        available |= ready
        sources[name] = {"state": "ready" if ready else "waiting", "indicator": state,
                         "count": len(items), "providers": providers}
    return (indicator_state(agents) if available else None), sources


def publish_status(connection, state, applied, sources, switch_seconds, error=None):
    path = RUNTIME / "status.json"
    staging = path.with_suffix(".new")
    status = {"pid": os.getpid(), "updatedAt": time.time(), "connection": connection,
              "desired": state, "applied": applied, "sources": sources,
              "switchSeconds": switch_seconds, "error": error}
    staging.write_text(json.dumps(status))
    staging.replace(path)


async def select_face(band, state):
    entry = FACES[state]
    face_id, name = entry["id"], entry["name"]
    started = time.monotonic()
    with suppress(TimeoutError):
        await asyncio.wait_for(band.set_watchface(face_id), 2)
    for attempt in range(2):
        if attempt:
            await asyncio.sleep(0.25)
        faces = await asyncio.wait_for(band.list_watchfaces(), 4)
        if any(face.id == face_id and face.name == name and face.active for face in faces):
            elapsed = time.monotonic() - started
            print(f"{state}: {name} confirmed in {elapsed:.2f}s", flush=True)
            return elapsed
    raise RuntimeError(f"手环未确认表盘 {name}，请运行 install_faces.py check")


async def watch(open_band, connection_errors):
    band = None
    applied = None
    state = None
    sources = {}
    switch_seconds = None
    last_error = None
    retry_at = 0
    try:
        while True:
            try:
                state, sources = await asyncio.to_thread(read_sources)
                if band is None or not band.client.is_connected:
                    if time.monotonic() >= retry_at:
                        publish_status("connecting", state, applied, sources, switch_seconds)
                        band, _, _ = await open_band()
                        applied = None
                        state, sources = await asyncio.to_thread(read_sources)
                if band is not None and band.client.is_connected and state is not None and state != applied:
                    publish_status("connected", state, applied, sources, switch_seconds)
                    switch_seconds = await select_face(band, state)
                    applied = state
            except connection_errors as error:
                if band is not None:
                    with suppress(Exception):
                        await asyncio.wait_for(band.disconnect(), 3)
                    band = None
                retry_at = time.monotonic() + 6
                message = str(error) or type(error).__name__
                if message != last_error:
                    print(message, file=sys.stderr, flush=True)
                last_error = message
            except (ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
                message = str(error)
                if message != last_error:
                    print(message, file=sys.stderr, flush=True)
                last_error = message
            else:
                last_error = None
            connection = "connected" if band is not None and band.client.is_connected else "disconnected"
            try:
                publish_status(connection, state, applied, sources, switch_seconds, last_error)
            except OSError as error:
                print(f"Status file unavailable: {error}", file=sys.stderr, flush=True)
            await asyncio.sleep(0.6)
    finally:
        if band is not None:
            await band.disconnect()


async def main(once):
    from bleak.exc import BleakError
    from install_faces import open_band

    if once:
        band, _, _ = await open_band()
        try:
            await select_face(band, once)
        finally:
            await band.disconnect()
    else:
        await watch(open_band, (BleakError, OSError, RuntimeError))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", choices=FACES)
    args = parser.parse_args()
    try:
        with band_lock():
            asyncio.run(main(args.once))
    except (OSError, RuntimeError) as error:
        parser.exit(1, (str(error) or type(error).__name__) + "\n")
