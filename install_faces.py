import argparse
import asyncio
from contextlib import suppress
from getpass import GetPassWarning, getpass
from pathlib import Path
import sys
import warnings

from band_config import (
    FIRMWARE, FACES, MODEL, RUNTIME, band_lock, device_credentials, face_files, load_device, read_log_key,
    save_device,
)


sys.path.insert(0, str(RUNTIME / "vendor/mibandlinux-source"))


async def open_band(credentials=None):
    from Foundation import NSUUID
    from bleak import BleakScanner
    from bleak.backends.corebluetooth.CentralManagerDelegate import CentralManagerDelegate
    from bleak.backends.device import BLEDevice
    from bleak.exc import BleakError
    from mibandlinux import client

    address, key = credentials or load_device()
    manager = CentralManagerDelegate()
    await asyncio.wait_for(manager.wait_until_ready(), 8)
    cached = manager.central_manager.retrievePeripheralsWithIdentifiers_(
        [NSUUID.alloc().initWithUUIDString_(address)]
    )
    if cached:
        peripheral = cached[0]
        device = BLEDevice(address, peripheral.name(), (peripheral, manager))
    else:
        device = await BleakScanner.find_device_by_filter(
            lambda discovered, _: discovered.address.upper() == address, timeout=12,
        )
        if device is None:
            raise RuntimeError("找不到手环，请检查距离、Mac 蓝牙权限和手机连接")
        peripheral = device.details[0]

    async def mac_device(requested_address):
        if requested_address.upper() == address:
            return device

    # The upstream client accepts an already discovered device through this lookup.
    previous = client._bluez_connected_device
    client._bluez_connected_device = mac_device
    band = client.MiBand8(address, key, phone_name="MI 8", region="CN")
    try:
        await asyncio.wait_for(band.connect(), 25)
        channel = band.ch_read

        async def send_ack(data):
            try:
                await channel._raw_write(data)
            except BleakError:
                if band.client.is_connected:
                    raise

        # CoreBluetooth can disconnect with an upstream background ACK still pending.
        channel._bg_write = lambda data: asyncio.create_task(send_ack(data))

        info = await band.device_info()
        if (info.model, info.firmware) != (MODEL, FIRMWARE):
            raise RuntimeError(f"当前设备型号或固件未验证（{info.model} / {info.firmware}）")
        return band, info, peripheral
    except BaseException as error:
        with suppress(Exception):
            await asyncio.wait_for(band.disconnect(), 5)
        if isinstance(error, client.AuthError):
            raise RuntimeError("手环拒绝了配对密钥，请确认密钥对应这只手环") from None
        raise
    finally:
        client._bluez_connected_device = previous


async def install(band, files, peripheral):
    from desk_indicator import select_face

    current = {face.id: face.name for face in await band.list_watchfaces()}
    for entry, _ in files:
        face_id, name = entry["id"], entry["name"]
        if face_id in current and current[face_id] != name:
            raise RuntimeError(f"表盘 ID {face_id} 已被占用")

    upload = band.ch_upload
    if upload is not None and "write-without-response" in upload.char.properties:
        async def paced_write(payload):
            deadline = asyncio.get_running_loop().time() + 8
            while not peripheral.canSendWriteWithoutResponse():
                if asyncio.get_running_loop().time() >= deadline:
                    raise TimeoutError("Mac 蓝牙写入队列持续繁忙")
                await asyncio.sleep(0.005)
            await upload.client.write_gatt_char(upload.char, payload, response=False)
            await asyncio.sleep(0)

        upload._raw_write = paced_write

    for entry, data in files:
        face_id, name = entry["id"], entry["name"]
        if current.get(face_id) == name:
            print(f"{name} 已安装", flush=True)
            continue
        print(f"正在传输 {name}，请保持手环靠近 Mac", flush=True)
        await band.install_watchface(data, activate=False)
        for _ in range(5):
            await asyncio.sleep(0.9)
            faces = await band.list_watchfaces()
            if any(face.id == face_id and face.name == name for face in faces):
                break
        else:
            raise RuntimeError(f"手环未确认 {name} 安装成功")
        print(f"{name} 已安装", flush=True)

    await select_face(band, "idle")


async def run(args):
    from mibandlinux import client

    if args.action == "scan":
        results = await client.scan()
        for device, rssi in results:
            print(f"{device.address}  {device.name or 'Unknown'}  {rssi} dBm")
        if not results:
            print("未找到手环。请唤醒手环并暂时关闭手机蓝牙，然后重试")
        return

    credentials = None
    files = None
    if args.action == "pair":
        if args.log_zip is not None:
            key = read_log_key(args.log_zip)
        else:
            with warnings.catch_warnings():
                warnings.simplefilter("error", GetPassWarning)
                key = getpass("手环配对密钥（输入不回显） ").strip()
        credentials = device_credentials(args.address, key)
    if args.action == "install":
        files = face_files(client.parse_watchface)

    band, info, peripheral = await open_band(credentials)
    try:
        print(f"已连接 {info.model}，固件 {info.firmware}", flush=True)
        if credentials is not None:
            save_device(*credentials)
            print("配对已保存在本机")
        elif files is not None:
            await install(band, files, peripheral)
        else:
            current = {(face.id, face.name) for face in await band.list_watchfaces()}
            for entry in FACES.values():
                installed = (entry["id"], entry["name"]) in current
                print(f'{entry["name"]}  {"已安装" if installed else "未安装"}')
    finally:
        with suppress(Exception):
            await asyncio.wait_for(band.disconnect(), 5)


if __name__ == "__main__":
    from bleak.exc import BleakError

    parser = argparse.ArgumentParser(description="配对小米手环 8 并安装状态表盘")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("scan", help="扫描附近的手环并显示 macOS 蓝牙 UUID")
    pair = commands.add_parser("pair", help="验证并保存你自己的手环配对密钥")
    pair.add_argument("address")
    pair.add_argument("--log-zip", type=Path, help="小米运动健康导出的本地日志 ZIP")
    commands.add_parser("install", help="上传并检查三个状态表盘")
    commands.add_parser("check", help="检查连接与三个表盘的安装状态")
    args = parser.parse_args()
    try:
        with band_lock():
            asyncio.run(run(args))
    except GetPassWarning:
        parser.exit(1, "请在支持隐藏输入的终端中运行 pair\n")
    except (BleakError, OSError, RuntimeError, ValueError) as error:
        parser.exit(1, (str(error) or type(error).__name__) + "\n")
