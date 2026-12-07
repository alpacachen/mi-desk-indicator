"""Build the bundled Band 8 watchfaces and preview."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlretrieve


ROOT = Path(__file__).resolve().parent
PACKER = "https://github.com/ptrinh/miband-hack.git"
REVISION = "431395268bf170df50952807087a76b58645d9d1"
MI8_PACKER = "https://raw.githubusercontent.com/zhy8388608/Mi8WfBinTool/5e4195ce91b9d8810a7a2233c96b4cba44184adc/Mi8WfBinTool.java"

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--js-blink", type=Path, metavar="OUTPUT", help="build the experimental JavaScript face")
args = parser.parse_args()

with TemporaryDirectory(prefix="mi-desk-faces-") as directory:
    temporary = Path(directory)
    tools = temporary / "miband-hack"
    art = temporary / "art"
    subprocess.run(["git", "init", "-q", tools], check=True)
    subprocess.run(["git", "-C", tools, "fetch", "-q", "--depth=1", PACKER, REVISION], check=True)
    subprocess.run(["git", "-C", tools, "checkout", "-q", "--detach", REVISION], check=True)
    subprocess.run([sys.executable, ROOT / "robot_art.py", art], check=True)
    command = ["bun", ROOT / "pack_robot.ts", tools, art, ROOT]
    if args.js_blink:
        # Use the Band 8 tool's v6 layout for the script and action resources.
        intermediate = temporary / "js-blink.bin"
        unpacked = temporary / "blink"
        packer = temporary / "Mi8WfBinTool.java"
        subprocess.run([*command, intermediate], check=True)
        urlretrieve(MI8_PACKER, packer)
        subprocess.run(["java", packer, "unpack", intermediate, unpacked, "mi8"], check=True)
        definition = unpacked / "wfDef.json"
        face = json.loads(definition.read_text())
        script, = (item for item in face["elementsNormal"] if item["type"] == "type_element_js")
        script["jsImgList"] = ["eyes-open.bin", "eyes-closed.bin"]
        definition.write_text(json.dumps(face))
        subprocess.run(["java", packer, "pack", unpacked, args.js_blink.resolve(), "mi8"], check=True)
    else:
        subprocess.run(command, check=True)
        shutil.copyfile(art / "preview.png", ROOT / "preview.png")
