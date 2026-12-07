from contextlib import contextmanager
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import re
from tempfile import NamedTemporaryFile
from uuid import UUID
from zipfile import BadZipFile, ZipFile

from agent_events import RUNTIME


WATCHFACES = Path(__file__).with_name("watchfaces")
FACES = json.loads((WATCHFACES / "manifest.json").read_text())
MODEL = "M2239B1"
FIRMWARE = "1.8.124"
LOG_NAMES = {"xiaomifit.main", "xiaomifit.device", "transfer.device"}
LOG_KEY = re.compile(rb'\bencryptKey[\\"\s:=]{1,24}(?:0x)?([0-9a-f]{32})(?![0-9a-z])', re.I)


def read_log_key(path):
    try:
        with ZipFile(path) as archive:
            current, rotated = [], []
            for entry in archive.infolist():
                name = PurePosixPath(entry.filename).name.lower()
                stem, extension, suffix = name.partition(".log")
                if not entry.is_dir() and stem in LOG_NAMES and extension:
                    (rotated if suffix else current).append(entry)

            for entries in (current, rotated):
                if sum(entry.file_size for entry in entries) > 64 * 1024**2:
                    raise ValueError("日志包中的记录过大，请重新导出最新日志")
                keys = {
                    match.group(1).lower()
                    for entry in entries
                    for match in LOG_KEY.finditer(archive.read(entry))
                }
                if len(keys) == 1:
                    return keys.pop().decode("ascii")
                if keys:
                    raise ValueError("日志中有多把配对密钥，请同步目标手环后重新导出最新日志")
    except (BadZipFile, NotImplementedError, RuntimeError):
        raise ValueError("无法读取日志 ZIP，请提供小米运动健康导出的原始日志包") from None
    raise ValueError("日志中没有找到配对密钥，请同步手环后重新导出日志")


def device_credentials(address, key):
    try:
        address = str(UUID(address)).upper()
    except (ValueError, AttributeError):
        raise ValueError("请输入 scan 显示的 macOS 蓝牙 UUID") from None
    if not isinstance(key, str) or not re.fullmatch(r"[0-9a-fA-F]{32}", key):
        raise ValueError("配对密钥应为 32 个十六进制字符")
    return address, bytes.fromhex(key)


def load_device():
    try:
        devices = json.loads((RUNTIME / "device.json").read_text())["devices"]
        saved, = devices
        return device_credentials(saved["mac"], saved["encrypt_key"])
    except FileNotFoundError:
        raise RuntimeError("请先运行 install_faces.py pair 完成配对") from None
    except (KeyError, TypeError, ValueError):
        raise RuntimeError("本地配对配置无效，请重新运行 pair") from None


def save_device(address, key):
    path = RUNTIME / "device.json"
    with NamedTemporaryFile(dir=RUNTIME, mode="w", encoding="utf-8", delete=False) as temp:
        staging = Path(temp.name)
        try:
            json.dump({"devices": [{"mac": address, "encrypt_key": key.hex()}]}, temp)
            temp.flush()
            os.replace(staging, path)
        finally:
            staging.unlink(missing_ok=True)


@contextmanager
def band_lock():
    with (RUNTIME / "bluetooth.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("手环正被另一条命令或后台服务使用，请先停止服务") from None
        yield


def face_files(parse_watchface):
    files = []
    for entry in FACES.values():
        data = (WATCHFACES / entry["filename"]).read_bytes()
        if (
            sha256(data).hexdigest() != entry["sha256"]
            or parse_watchface(data) != (entry["id"], entry["name"])
            or data[0x1C] != 2
        ):
            raise RuntimeError(f'表盘文件校验失败 {entry["filename"]}')
        files.append((entry, data))
    return files
