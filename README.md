# 手环状态灯

把小米手环 8 变成 Mac 上的 Agent 状态灯。打开这个仓库后，把下面这句话交给本机的 AI 编程助手。

> 请按这个 README 在这台 Mac 上安装手环状态灯，接入我正在用的 Agent，并验证手环能收到状态变化。需要我提供小米运动健康日志 ZIP，或操作手机和手环时，再告诉我。

## 安装前确认手环 8 的限制

| 项目 | 实际行为 |
| --- | --- |
| 兼容范围 | 已验证小米手环 8 标准版（M2239B1）、国行固件 **1.8.124**。安装工具按型号和固件精确校验。NFC 版、Pro 版、其他代际和固件暂无兼容验证。遇到不匹配时保留现有配置，并报告读到的型号和固件。 |
| 状态怎么显示 | Mac 通过蓝牙在三张静态表盘之间切换。每张都显示横屏时间、对应颜色和机器人表情。表盘切换本身不会主动唤醒全亮屏幕，也不会发送消息或振动。 |
| 放桌上怎么看 | 在手环的「设置 → 显示」里开启「息屏显示」，需要整天可见时检查开启时段。息屏亮度和可见时段由手环设置决定，开启后也会增加耗电。关闭息屏显示时，需要唤醒手环才能看到当前状态。[小米手环 8 官方 FAQ](https://www.mi.com/uk/support/faq/details/KA-231471/) |
| 手环 App 与动画 | 小米手环 8 的社区 JS 小程序以表盘为载体。官方小游戏也要从表盘点进单独的游戏页面。本项目没有独立的手环 App，原位眨眼在 1.8.124 真机上没有跑通，发布版在亮屏和息屏时都使用静态表情。[小米官方 FAQ](https://www.mi.com/uk/support/faq/details/KA-231471/)、[社区小程序作者说明](https://www.bandbbs.cn/threads/6619/) |
| 连接与更新 | 每个后台实例配置一只手环。首次配对需要小米运动健康日志，安卓导出已验证，iPhone 导出暂未验证。配对完成后由 Mac 直连。Mac 休眠、手环离开蓝牙范围或被手机抢连时，手环可能保留上一次的表盘。重新连接后服务会同步当前可用的状态。 |

## 给执行安装的 Agent

**完成条件。** 应用已安装，手环上的三张表盘已经校验，后台服务已启动且连到手环，至少一次状态变化得到手环确认。按用户指定的 Agent 接入状态来源。用于桌面息屏显示时，请用户开启息屏显示，并确认手环放在桌上时能看见时间和灯色。只能完成其中几项时，在最后明确列出已验证的结果和具体阻塞。

先确认你能在用户的 Mac 上执行命令。远程容器只适合检查源码和运行单元测试，蓝牙和用户级后台服务需要在实际连手环的 Mac 上操作。

### 1. 检查环境并安装应用

在仓库根目录检查环境。安装需要 macOS 14 或以上、Python 3.11 或以上、Git，以及带 Swift 6.2 或以上版本的 Xcode 或 Command Line Tools。真机构建环境为 Apple Silicon、macOS 27.2.1。

```bash
sw_vers
python3 --version
git --version
xcrun swiftc --version
```

```bash
runtime="$HOME/Library/Application Support/Mi Desk Indicator"
app="$HOME/Applications/手环状态灯.app"
domain="gui/$(id -u)"
label="local.mi-desk-indicator"
service="$domain/$label"
job="$HOME/Library/LaunchAgents/$label.plist"
py="$runtime/venv/bin/python"
```

后续命令使用这些变量。工具每次启动新 shell 时，在同一次调用里重新定义所需变量。

先检查应用、`$job`、`$py` 和服务是否已存在。现有服务运行正常且用户只要求接入 Agent 时，复用这套安装并跳到接入步骤。首次安装或用户要求更新时，运行以下命令。已运行的服务可以在控制台点「停止服务」，或在执行更新前对已加载的服务运行 `launchctl bootout "$service"`。

```bash
bash app/install.sh
```

安装器下载依赖、构建应用并写入 LaunchAgent 文件。确认命令成功退出且应用和 LaunchAgent 文件都存在，再做蓝牙配对。

### 2. 配对并校验表盘

- 如果已有 `$runtime/device.json`，先复用它。服务已停止时，运行 `"$py" "$runtime/install_faces.py" check`。已连接且缺少表盘时，跳到本节的上传命令。三张表盘齐全时，进入启动步骤。
- 首次配对时，请用户提供这只手环的小米运动健康日志 ZIP。让用户把 ZIP 放在这台 Mac 上，提供本地路径即可。还没导出时，把[日志导出步骤](#导出配对日志)交给用户。
- 让用户将手环靠近 Mac，暂时关闭手机蓝牙。运行下面的扫描命令。macOS 若弹出蓝牙授权提示，交给用户处理。出现多只候选设备时，请用户指认自己的手环。

```bash
"$py" "$runtime/install_faces.py" scan
```

把 `手环UUID` 替换为 `scan` 给出的 macOS 蓝牙 UUID，ZIP 换成用户提供的路径。由 Agent 直接运行命令。工具会在 Mac 上读取日志，通过蓝牙验证，再把密钥保存在本机。日志 ZIP 和 `device.json` 都含配对凭据，请留在本机。会话中只需记录路径和配对结果。

```bash
"$py" "$runtime/install_faces.py" pair 手环UUID --log-zip "/实际路径/手环日志.zip"
```

成功时会打印型号、固件和「配对已保存在本机」。继续上传并用 `check` 读取手环上的表盘列表。上传可能需要几分钟。

```bash
"$py" "$runtime/install_faces.py" install
"$py" "$runtime/install_faces.py" check
```

预期 `Desk Light Happy`、`Desk Light Focus` 和 `Desk Light Frown` 都显示「已安装」。`check` 的退出码只表示检查命令是否成功执行，还要核对每张表盘的结果。蓝牙设备命令和后台服务共用一把连接锁，完成检查后再启动服务。导入可重复运行，程序会跳过已安装的表盘。首次安装需要给三张表盘留出空间，表盘可装数量取决于手环上已有表盘占用的空间。[小米手环 8 官方 FAQ](https://www.mi.com/uk/support/faq/details/KA-231471/)

### 3. 启动服务

打开控制台。可通过终端启动服务，也可以在应用中点「启动服务」。

```bash
open "$app"
launchctl enable "$service"
if ! launchctl print "$service" >/dev/null 2>&1; then
  launchctl bootstrap "$domain" "$job"
fi
```

如果服务已加载且没有运行中的 PID，执行 `launchctl kickstart "$service"`。等服务连接后，运行 `launchctl print "$service"` 确认进程状态，再读下面的 JSON。确认 `pid` 对应当前进程、`updatedAt` 最近更新、`connection` 为 `connected`。连接不成功时查看 `$runtime/service.log` 和状态文件里的 `error`。

```bash
"$py" -m json.tool "$runtime/status.json"
```

#### 断线后如何自动恢复

后台发现断线后会先用 Mac 保存的设备记录直连。失败后依次等待 1、2、4、8、15 秒，之后每次等待 15 秒再试。等待时间不含扫描和连接耗时。重试时会扫描已配对的 UUID。有设备记录时先扫 4 秒，收不到广播仍会尝试直连，避免漏掉已被 macOS 连接的手环。

连续 2 分钟没有切换表盘，或后台轮询中断超过 15 秒（比如 Mac 刚从睡眠中恢复），后台会读取一次电量来检查连接，无需亮屏或振动。连续 5 次超时时，后台会退出并由 launchd 自动拉起，15 分钟内最多触发一次。这只影响状态灯服务，不会重启 Mac 蓝牙。

断线时 `applied` 会清空。重连后后台重新读取 Agent 状态，切换表盘并向手环确认。确认 `connection` 为 `connected`、`desired` 和 `applied` 相同且非空，即可判断状态已同步。如果手机还连着手环，请先断开手机连接，再等后台自动恢复。

### 4. 接入用户正在使用的 Agent

| 来源 | 执行步骤 |
| --- | --- |
| Orca | 检查 `/Applications/Orca.app/Contents/Resources/bin/orca`，在控制台启用「Orca」。服务只读取本机 Orca 管理的会话，接入无需 MCP 或 Skill。 |
| Codex CLI | 运行 `"$py" "$runtime/agent_events.py" snippet codex`，把生成的 Hook 条目合并到 `~/.codex/hooks.json`。自定义了 Codex 用户目录时使用对应的 `hooks.json`。请用户在 Codex CLI 的 `/hooks` 中审核并信任条目。[Codex Hooks 文档](https://learn.chatgpt.com/docs/hooks) |
| Claude Code | 运行 `"$py" "$runtime/agent_events.py" snippet claude`，把生成的条目合并到 `~/.claude/settings.json` 的 `hooks` 对象，可用 `/hooks` 检查。[Claude Code Hooks 文档](https://code.claude.com/docs/en/hooks) |
| 其他工具 | 启用「本地 Hook」，让 Agent 在生命周期事件里调用 `"$py" "$runtime/agent_events.py" report 工具名 会话标识 状态`。同一个会话使用稳定标识。 |

使用 Hook 时启用「本地 Hook」。两个来源默认开启。Agent 可在 `$runtime/preferences.json` 里检查 `orca` 和 `hooks` 两个布尔值，按用户选择更新对应字段，也可以通过控制台切换。合并 Hook 配置时保留用户已有的同名事件和处理器。Orca 已做过真机测试，Codex CLI 和 Claude Code 的事件映射已用模拟输入验证，接入后应再观察一次真实会话事件。

通用上报接受 `working`、`waiting`、`idle`、`failed`、`interrupted` 和 `clear`。主动取消时上报 `idle`，需要提示用户处理的中断上报 `interrupted`。`clear` 删除指定会话状态。连续一小时无更新的本地事件会过期。

### 5. 验证灯色并清理测试事件

启用「本地 Hook」后，给本次测试单独取一个会话 ID，并记录生成的 `test_session`。如果后续命令在新的 shell 中执行，继续使用同一个 ID。若只为本次试灯临时开启 Hook，清理测试事件后恢复原设置。

```bash
test_session="desk-setup-$(uuidgen)"
"$py" "$runtime/agent_events.py" report demo "$test_session" working
```

等一次同步，再读 `$runtime/status.json`。用同一个 ID 依次上报下一种状态，每次等手环确认后再继续。

| 上报值 | 仅有这个测试会话时 JSON 中的 `applied` | 表盘 |
| --- | --- | --- |
| `working` | `working` | 黄色 · Focus |
| `waiting` | `attention` | 红色 · Frown |
| `idle` | `idle` | 绿色 · Happy |

`desired` 是汇总后的目标，`applied` 是最近一次从手环读回确认的表盘状态。验证切换时，确认服务保持 `connected`、状态文件在更新，且 `applied` 跟随 `desired` 发生变化。读回只能确认当前表盘，屏幕是否可见请用户看一眼。若没有可用的状态来源，`desired` 为 `null`，手环可能仍显示上一次的状态。

真实会话也参与汇总，红灯优先于黄灯，黄灯优先于绿灯。如果安装助手所在的会话正在运行，测试结束后也可能继续亮黄灯。查 `sources` 确认哪个来源还在上报，保留其他会话的状态。

测试结束或中途失败后，清理本次事件。保留其他会话的记录。

```bash
"$py" "$runtime/agent_events.py" report demo "$test_session" clear
```

最后告诉用户应用的位置、使用的状态来源、手环确认过的状态，以及还需要他们操作的步骤。

## 导出配对日志

已有本地日志 ZIP 时，直接把文件路径交给安装 Agent。其余步骤由 Agent 执行。安卓手机首次导出时，保留小米运动健康中的现有手环绑定。

1. 在「小米运动健康 → 设备」里同步自己的手环，等 App 提示同步成功。
2. 打开「我的 → 关于」，快速连点橙色应用图标约 10 次，确认日志导出或迁移提示。
3. 在手机文件管理器打开「下载 → wearablelog」，把最新的 `…log.zip` 传到自己的 Mac，在聊天里引用文件或提供路径。导出入口和目录会随小米运动健康版本变化。[安卓日志导出步骤](https://github.com/gdincu/MiBandKey#usage)

本地取钥已用小米手环 8 的实际日志 ZIP 验证。iPhone 和没有这个导出入口的 App 版本暂未验证。

## 故障定位

| 现象 | 处理 |
| --- | --- |
| 扫描没有结果 | 请用户临时关闭手机蓝牙并唤醒手环。检查终端进程的 macOS 蓝牙权限，再扫描。 |
| ZIP 没有可用记录，或同一批日志有多个候选 | 请用户同步目标手环后重新导出最新 ZIP。工具优先读当前日志，缺少记录时才查归档日志。 |
| 手环拒绝密钥 | 核对 UUID 和日志来自同一只手环。设备如果解绑或恢复过出厂设置，请用户从当前绑定重新导出 ZIP。 |
| 表盘导入失败 | 确认后台服务已停止。传输超时可把手环靠近 Mac 后重试。手环空间不足时，由用户选择要清理的旧表盘，再重试导入。 |
| 后台未连接或状态文件停止更新 | 确认 Mac 处于唤醒状态、手环在蓝牙范围内、手机未占用连接。再看 LaunchAgent 的 PID、`updatedAt` 和 `error`。上次显示的颜色可能已经过时。 |
| 已连接，但灯色未更新 | 查 `sources`、`desired` 和 `applied`。`desired` 为 `null` 时，先恢复至少一个状态来源。需要直接检查表盘时，先停服务再运行 `check`，结束后恢复服务。 |
| 已确认切换，但桌上的屏幕没亮 | 检查手环是否打开息屏显示，以及当前时间是否在开启时段。轻触唤醒后确认灯色，再等手环进入息屏确认桌面显示。 |
| 手环时间偏差 | 表盘读取手环自己的时钟。可用小米运动健康校时，断开手机蓝牙后再恢复 Mac 服务。 |

本机数据位于 `~/Library/Application Support/Mi Desk Indicator/`。`device.json` 以 `0600` 保存配对密钥。上报数据库保存工具名、会话标识哈希、状态和更新时间。诊断时可以用 `status.json` 和日志的信息定位问题，向外分享前只摘取必要的错误信息。

## 给使用者

把手环横放在显示器旁，在手环上打开「息屏显示」。表盘会显示手环自己的时间。绿灯表示空闲，黄灯表示运行，红灯表示等待处理或失败。Mac 控制台和菜单栏可以启停服务。要恢复使用自带表盘，先停止服务，再在手环上选择表盘。要切回状态灯，重新启动服务即可。

![三张横屏表盘的预览，从上到下依次是绿色笑脸、黄色专注、红色皱眉。](watchfaces/preview.png)

## 开发

| 路径 | 职责 |
| --- | --- |
| `app/` | SwiftUI 控制台和安装器 |
| `install_faces.py`、`band_config.py` | 设备配对、锁、表盘校验及安装 |
| `desk_indicator.py`、`agent_events.py` | 会话状态汇总、蓝牙切换和本地事件入口 |
| `watchfaces/` | 图稿、打包脚本、已生成的三款表盘与校验清单 |

运行本地测试。

```bash
python3 -B -m unittest discover -s tests
```

重新生成表盘时，安装 [Bun](https://bun.sh/)，再执行以下命令。脚本使用固定版本的打包器生成表盘、清单和预览。手环会复用已安装的表盘 ID，发布新表盘内容时应分配新 ID。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install Pillow==13.0.0
.venv/bin/python watchfaces/build.py
```

JS 眨眼实验保留在 [`watchfaces/robot_blink.js`](watchfaces/robot_blink.js) 和 `build.py --js-blink` 中。试验包已能装到 1.8.124，亮屏点眼睛后仍未看到眨眼，息屏包也没有 JS 入口。安装器只发放上面三张静态表盘。[手环 8 v6 打包工具](https://github.com/zhy8388608/Mi8WfBinTool)

## 许可证

项目源代码和表盘作品使用 [GNU AGPL-3.0-only](LICENSE)。蓝牙通信使用 [mibandlinux](https://github.com/gustavonunes01/mibandlinux)，表盘打包使用 [miband-hack](https://github.com/ptrinh/miband-hack)。数字字形基于 [IBM Plex Mono](https://github.com/google/fonts/tree/633f3200539c52ee0aba2dfd7f46921417a81877/ofl/ibmplexmono)，字体保留原始 [SIL Open Font License 1.1](watchfaces/fonts/OFL.txt)。本项目为独立社区项目。
