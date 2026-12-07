from pathlib import Path
from tempfile import TemporaryDirectory
import stat
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import agent_events
import band_config
import desk_indicator


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.database = self.root / "agent-events.sqlite3"
        for patcher in (
            patch.multiple(agent_events, RUNTIME=self.root, DATABASE=self.database),
            patch.object(band_config, "RUNTIME", self.root),
            patch.object(desk_indicator, "DATABASE", self.database),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_credential_validation_and_permissions(self):
        with self.assertRaisesRegex(RuntimeError, "请先运行"):
            band_config.load_device()
        address = "01234567-89ab-cdef-0123-456789abcdef"
        with self.assertRaises(ValueError):
            band_config.device_credentials(address, "invalid")
        credentials = band_config.device_credentials(address, "00" * 16)
        band_config.save_device(*credentials)
        self.assertEqual(band_config.load_device(), credentials)
        self.assertEqual(stat.S_IMODE((self.root / "device.json").stat().st_mode), 0o600)

    def test_pairing_log_prefers_current_records(self):
        path = self.root / "Mi Fitness log.zip"
        key = "a1" * 16
        with ZipFile(path, "w") as archive:
            archive.writestr("XiaomiFit.main.log.bak.1", "encryptKey=" + "b2" * 16)
            archive.writestr("nested/XiaomiFit.main.log", f'"encryptKey":"0x{key.upper()}"')
            archive.writestr("XiaomiFit.device.log", f"encryptKey={key}\n")
        self.assertEqual(band_config.read_log_key(path), key)
        with ZipFile(path, "a") as archive:
            archive.writestr("Transfer.device.log", "encryptKey=" + "c3" * 16)
        with self.assertRaisesRegex(ValueError, "多把配对密钥"):
            band_config.read_log_key(path)

    def test_empty_and_invalid_pairing_logs(self):
        path = self.root / "invalid.zip"
        path.write_text("invalid")
        with self.assertRaisesRegex(ValueError, "无法读取日志 ZIP"):
            band_config.read_log_key(path)
        with ZipFile(path, "w") as archive:
            archive.writestr("XiaomiFit.main.log", "encryptKey=" + "a1" * 17)
        with self.assertRaisesRegex(ValueError, "没有找到配对密钥"):
            band_config.read_log_key(path)
        with ZipFile(path, "a") as archive:
            archive.writestr("XiaomiFit.main.log.bak.1", "encryptKey=" + "b2" * 16)
        self.assertEqual(band_config.read_log_key(path), "b2" * 16)

    def test_bluetooth_lock_excludes_other_commands(self):
        with band_config.band_lock():
            with self.assertRaises(RuntimeError), band_config.band_lock():
                self.fail("A second command started while BLE was in use")
        with band_config.band_lock():
            pass

    def test_bundled_faces(self):
        def parse_header(data):
            self.assertEqual(data[:2], b"\x5a\xa5")
            return tuple(data[offset:].split(b"\0", 1)[0].decode() for offset in (0x28, 0x68))

        files = band_config.face_files(parse_header)
        self.assertEqual(set(band_config.FACES), {"idle", "working", "attention"})
        self.assertEqual(len({entry["id"] for entry, _ in files}), 3)

    def test_priority_and_clearing_last_session(self):
        (self.root / "preferences.json").write_text('{"orca": false}')
        self.assertIsNone(desk_indicator.read_sources()[0])
        agent_events.report("demo", "one", "working")
        self.assertEqual(desk_indicator.read_sources()[0], "working")
        agent_events.report("demo", "two", "waiting")
        self.assertEqual(desk_indicator.read_sources()[0], "attention")
        agent_events.report("demo", "two", "idle")
        self.assertEqual(desk_indicator.read_sources()[0], "working")
        agent_events.report("demo", "two", "clear")
        agent_events.report("demo", "one", "clear")
        self.assertEqual(desk_indicator.read_sources()[0], "idle")
