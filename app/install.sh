#!/bin/bash
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
support="$HOME/Library/Application Support/Mi Desk Indicator"
applications="$HOME/Applications"
label="local.mi-desk-indicator"
domain="gui/$(id -u)"
job="$HOME/Library/LaunchAgents/$label.plist"
app="$applications/手环状态灯.app"
identifier="local.mi.desk-light"
python="$support/venv/bin/python"

if [[ "$(uname -s)" != "Darwin" ]]; then
    echo "安装需要 macOS。" >&2
    exit 1
fi
if [[ -f "$job" ]] && [[ "$(launchctl print "$domain/$label" 2>/dev/null || true)" == *"path = $job"$'\n'* ]]; then
    echo "请在「手环状态灯」里停止服务后再运行安装器。" >&2
    exit 1
fi
if [[ -e "$app" ]]; then
    existing="$(/usr/libexec/PlistBuddy -c 'Print CFBundleIdentifier' "$app/Contents/Info.plist")"
    if [[ "$existing" != "$identifier" ]]; then
        echo "应用目录中已有一个同名应用，请先移开它。" >&2
        exit 1
    fi
fi
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else "需要 Python 3.11 或更新版本")'
xcrun --find swiftc >/dev/null

staging="$(mktemp -d)"
bundle="$staging/手环状态灯.app"
cleanup() {
    for file in "$staging/updated.plist" "$bundle/Contents/MacOS/DeskLight" "$bundle/Contents/Info.plist" "$bundle/Contents/_CodeSignature/CodeResources"; do
        if [[ -f "$file" ]]; then unlink "$file"; fi
    done
    for directory in "$bundle/Contents/_CodeSignature" "$bundle/Contents/MacOS" "$bundle/Contents" "$bundle" "$staging"; do
        if [[ -d "$directory" ]]; then rmdir "$directory"; fi
    done
}
trap cleanup EXIT
mkdir -p "$bundle/Contents/MacOS"
xcrun swiftc -O -parse-as-library -swift-version 6 -default-isolation MainActor \
    -enable-upcoming-feature NonisolatedNonsendingByDefault \
    -target "$(uname -m)-apple-macosx14.0" \
    "$root/app/DeskLight.swift" -o "$bundle/Contents/MacOS/DeskLight"

cat > "$bundle/Contents/Info.plist" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleIdentifier</key><string>local.mi.desk-light</string>
    <key>CFBundleExecutable</key><string>DeskLight</string>
    <key>CFBundleName</key><string>手环状态灯</string>
    <key>CFBundleDisplayName</key><string>手环状态灯</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleShortVersionString</key><string>1.0</string>
    <key>CFBundleVersion</key><string>1</string>
    <key>LSMinimumSystemVersion</key><string>14.0</string>
    <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
EOF
codesign --force --sign - "$bundle"
codesign --verify --strict "$bundle"

mkdir -p "$support" "$support/vendor" "$support/watchfaces" "$(dirname "$job")" "$applications"
chmod 700 "$support"
if [[ ! -x "$python" ]]; then
    python3 -m venv "$support/venv"
fi
"$python" -m pip install --disable-pip-version-check -r "$root/requirements.txt"

vendor="$support/vendor/mibandlinux-source"
revision=b39e2caefda46426230ccefdc67c97b17a371bbd
if [[ ! -d "$vendor/.git" ]]; then
    git init -q "$vendor"
fi
if [[ "$(git -C "$vendor" rev-parse --verify HEAD 2>/dev/null || true)" != "$revision" ]]; then
    git -C "$vendor" fetch -q --depth=1 https://github.com/gustavonunes01/mibandlinux.git "$revision"
    git -C "$vendor" checkout -q --detach "$revision"
fi

"$python" -B - "$staging/updated.plist" "$support" "$python" <<'PY'
import plistlib
from pathlib import Path
import sys

output, directory, python = sys.argv[1:]
support = Path(directory)
job = {
    "Label": "local.mi-desk-indicator",
    "ProgramArguments": [python, "-B", str(support / "desk_indicator.py")],
    "RunAtLoad": True,
    "KeepAlive": {"SuccessfulExit": False},
    "StandardOutPath": str(support / "service.log"),
    "StandardErrorPath": str(support / "service.log"),
    "Umask": 0o077,
}
Path(output).write_bytes(plistlib.dumps(job))
PY
plutil -lint "$staging/updated.plist"

for file in agent_events.py band_config.py desk_indicator.py install_faces.py; do
    install -m 600 "$root/$file" "$support/$file"
done
for file in manifest.json Desk-Light-Happy.bin Desk-Light-Focus.bin Desk-Light-Frown.bin; do
    install -m 600 "$root/watchfaces/$file" "$support/watchfaces/$file"
done
install -m 600 "$staging/updated.plist" "$job"
ditto "$bundle" "$app"
printf '已安装 %s\n接下来按 README 配对并安装表盘，再启动服务。\n' "$app"
