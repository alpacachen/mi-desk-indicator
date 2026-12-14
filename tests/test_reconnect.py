import asyncio
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, call, patch

import desk_indicator as service
from install_faces import find_band, serialize_acks


def fake_band():
    return SimpleNamespace(client=SimpleNamespace(is_connected=True),
                           disconnect=AsyncMock(), battery=AsyncMock())


class ReconnectTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.status = asyncio.Queue()
        self.select = AsyncMock(return_value=0.2)
        self.sources = Mock(return_value=("working", {}))
        self.enterContext(patch.multiple(
            service, publish_status=lambda *args: self.status.put_nowait(args),
            read_sources=self.sources, select_face=self.select, RETRY_DELAYS=(0,),
        ))

    async def next_status(self, connection):
        async with asyncio.timeout(4):
            while True:
                status = await self.status.get()
                if status[0] == connection:
                    return status

    def start_watch(self, opener):
        task = asyncio.create_task(service.watch(opener, (OSError, RuntimeError)))

        async def stop():
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

        self.addAsyncCleanup(stop)

    async def test_timeout_rescans_then_confirms_latest_state(self):
        band = fake_band()
        opener = AsyncMock(side_effect=[TimeoutError(), (band, None, None)])
        self.start_watch(opener)
        failed = await self.next_status("disconnected")
        self.assertIsNone(failed[2])
        self.assertIn("超时", failed[-1])
        restored = await self.next_status("connected")
        self.assertEqual(opener.await_args_list, [call(rescan=False), call(rescan=True)])
        self.assertEqual(restored[1:3], ("working", "working"))
        self.assertIsNone(restored[-1])

    async def test_disconnect_reapplies_even_if_agent_unchanged(self):
        first, second = fake_band(), fake_band()
        opener = AsyncMock(side_effect=[(first, None, None), (second, None, None)])
        self.start_watch(opener)
        await self.next_status("connected")
        first.client.is_connected = False
        await self.next_status("connected")
        first.disconnect.assert_awaited_once()
        self.assertEqual(self.select.await_args_list, [call(first, "working"), call(second, "working")])

    async def test_stale_connection_probe_clears_old_face_and_rereads_agent(self):
        first, second = fake_band(), fake_band()
        first.battery.side_effect = TimeoutError()
        self.sources.side_effect = [("working", {}), ("working", {}), ("idle", {})]
        with patch.object(service, "PROBE_INTERVAL", 0):
            self.start_watch(AsyncMock(side_effect=[(first, None, None), (second, None, None)]))
            await self.next_status("connected")
            failed = await self.next_status("disconnected")
            self.assertIsNone(failed[2])
            self.assertIsNone(failed[4])
            first.disconnect.assert_awaited_once()
            self.assertEqual((await self.next_status("connected"))[1:3], ("idle", "idle"))

    async def test_wake_probes_without_switching_again(self):
        band = fake_band()
        with patch.object(service, "time", wraps=service.time) as clock:
            clock.time.return_value = 100
            self.start_watch(AsyncMock(return_value=(band, None, None)))
            await self.next_status("connected")
            clock.time.return_value = 120
            await self.next_status("connected")
            band.battery.assert_awaited_once()
            self.select.assert_awaited_once()

    async def test_simultaneous_acks_complete_in_order(self):
        writes = []
        done = asyncio.Event()

        async def write(data):
            writes.append(("start", data))
            await asyncio.sleep(0)
            writes.append(("end", data))
            if data == 2:
                done.set()

        channel = fake_band()
        channel._raw_write = write
        with patch.dict("sys.modules", {"bleak.exc": SimpleNamespace(BleakError=OSError)}):
            serialize_acks(channel)
        channel._bg_write(1)
        channel._bg_write(2)
        await asyncio.wait_for(done.wait(), 1)
        self.assertEqual(writes, [("start", 1), ("end", 1), ("start", 2), ("end", 2)])

    async def test_repeated_timeouts_restart_only_supervised_job_with_cooldown(self):
        with TemporaryDirectory() as tmp, patch.object(service, "RUNTIME", Path(tmp)), \
                patch.dict(os.environ, XPC_SERVICE_NAME="other"):
            self.assertFalse(service.restart_due(5))
            os.environ["XPC_SERVICE_NAME"] = "local.mi-desk-indicator"
            opener = AsyncMock(side_effect=TimeoutError)
            with self.assertRaisesRegex(RuntimeError, "launchd"):
                await service.watch(opener, (OSError, RuntimeError))
            self.assertEqual(opener.await_count, 5)
            self.assertFalse(service.restart_due(6))

    async def test_discovery_prefers_matching_uuid_and_keeps_cache_as_fallback(self):
        manager, peripheral, fresh = Mock(), Mock(), Mock()
        manager.wait_until_ready = AsyncMock()
        cached = manager.central_manager.retrievePeripheralsWithIdentifiers_
        cached.return_value = [peripheral]
        scan = AsyncMock(side_effect=[fresh, None, TimeoutError(), None])
        modules = {
            "Foundation": Mock(),
            "bleak": SimpleNamespace(BleakScanner=SimpleNamespace(find_device_by_filter=scan)),
            "bleak.backends.corebluetooth.CentralManagerDelegate": SimpleNamespace(
                CentralManagerDelegate=lambda: manager),
            "bleak.backends.device": SimpleNamespace(BLEDevice=lambda *args: args[2][0]),
            "bleak.exc": SimpleNamespace(BleakError=OSError),
        }
        with patch.dict("sys.modules", modules):
            self.assertIs(await find_band("AB", False), peripheral)
            scan.assert_not_awaited()
            self.assertIs(await find_band("AB", True), fresh)
            match = scan.await_args.args[0]
            self.assertFalse(match(SimpleNamespace(address="CD"), None))
            self.assertTrue(match(SimpleNamespace(address="ab"), None))
            self.assertIs(await find_band("AB", True), peripheral)
            self.assertIs(await find_band("AB", True), peripheral)
            cached.return_value = []
            with self.assertRaisesRegex(RuntimeError, "找不到手环"):
                await find_band("AB", True)
