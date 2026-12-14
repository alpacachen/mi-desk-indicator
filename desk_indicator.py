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


RETRY_DELAYS = (1, 2, 4, 8, 15)
PROBE_INTERVAL = 120


def restart_due(timeouts):
    # Only exit under our KeepAlive job. A band left at home should not
    # cause constant process restarts, even across launchd invocations.
    if timeouts < 5 or os.getenv("XPC_SERVICE_NAME") != "local.mi-desk-indicator":
        return False
    marker = RUNTIME / "last-ble-restart"
    try:
        if marker.exists() and 0 <= time.time() - marker.stat().st_mtime < 900:
            return False
        marker.touch()
    except OSError:
        return False
    return True


async def close_band(band):
    if band is not None:
        with suppress(Exception):
            await asyncio.wait_for(band.disconnect(), 3)


async def watch(open_band, connection_errors):
    band = state = applied = switch_seconds = last_error = None
    sources = {}
    failures = timeouts = 0
    last_contact = last_poll = 0

    def report(connection):
        try:
            publish_status(connection, state, applied, sources, switch_seconds, last_error)
        except OSError as error:
            print(f"Status file unavailable: {error}", file=sys.stderr, flush=True)

    async def connecting():
        # The menu bar considers status older than 22 seconds stale.
        while True:
            report("connecting")
            await asyncio.sleep(5)

    try:
        while True:
            try:
                if band is not None and not band.client.is_connected:
                    await close_band(band)
                    band = applied = switch_seconds = None
                if band is None:
                    ticker = asyncio.create_task(connecting())
                    try:
                        async with asyncio.timeout(55):
                            band, _, _ = await open_band(rescan=failures > 0)
                    finally:
                        ticker.cancel()
                        with suppress(asyncio.CancelledError):
                            await ticker
                    last_contact = last_poll = time.time()
                # Re-read after connecting: the agent may have finished meanwhile.
                state, sources = await asyncio.to_thread(read_sources)
                now = time.time()
                if state is not None and state != applied:
                    switch_seconds = await select_face(band, state)
                    applied = state
                    last_contact = time.time()
                elif now - last_contact >= PROBE_INTERVAL or now - last_poll > 15 or now < last_poll:
                    # A stale CoreBluetooth connection can survive sleep. A read
                    # checks the live session without changing the face or buzzing.
                    await asyncio.wait_for(band.battery(), 5)
                    last_contact = time.time()
                last_poll = time.time()
                if not band.client.is_connected:
                    raise ConnectionError("蓝牙连接已断开")
            except connection_errors as error:
                await close_band(band)
                band = applied = switch_seconds = None
                failures += 1
                timeouts = timeouts + 1 if isinstance(error, TimeoutError) else 0
                message = str(error) or ("手环连接超时" if timeouts else type(error).__name__)
                if message != last_error or failures % 20 == 0:
                    print(f"第 {failures} 次连接失败，自动重试中：{message}", file=sys.stderr, flush=True)
                last_error = message
                report("disconnected")
                if restart_due(timeouts):
                    raise RuntimeError("连续超时，由 launchd 重启手环后台")
                await asyncio.sleep(RETRY_DELAYS[min(failures, len(RETRY_DELAYS)) - 1])
                continue
            except (ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
                message = str(error) or type(error).__name__
                if message != last_error:
                    print(message, file=sys.stderr, flush=True)
                last_error = message
            else:
                failures = timeouts = 0
                last_error = None
            report("connected" if band is not None and band.client.is_connected else "disconnected")
            await asyncio.sleep(0.6)
    finally:
        await close_band(band)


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
