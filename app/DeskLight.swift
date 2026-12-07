import AppKit
import Darwin
import SwiftUI

nonisolated enum Signal: String, Decodable, Sendable {
    case idle, working, attention

    var title: String {
        switch self {
        case .idle: "空闲"
        case .working: "运行中"
        case .attention: "需要处理"
        }
    }

    var color: Color {
        switch self {
        case .idle: .green
        case .working: .yellow
        case .attention: .red
        }
    }
}

nonisolated struct RuntimeStatus: Decodable, Sendable {
    struct Source: Decodable, Sendable {
        let state: String
        let count: Int?
        let providers: [String: Int]?
    }

    let pid: Int32
    let updatedAt: TimeInterval
    let connection: String
    let desired: Signal?
    let applied: Signal?
    let sources: [String: Source]
    let switchSeconds: Double?
    let error: String?
}

nonisolated struct Preferences: Codable, Equatable, Sendable {
    var orca = true
    var hooks = true
}

nonisolated enum LocalService {
    struct Job: Sendable {
        let loaded: Bool
        let pid: Int32?
    }

    enum CommandError: LocalizedError {
        case failed(String)

        var errorDescription: String? {
            switch self { case .failed(let output): output }
        }
    }

    static let home = FileManager.default.homeDirectoryForCurrentUser
    static let support = home.appending(path: "Library/Application Support/Mi Desk Indicator", directoryHint: .isDirectory)
    static let status = support.appending(path: "status.json")
    static let settings = support.appending(path: "preferences.json")
    static let log = support.appending(path: "service.log")
    static let label = "local.mi-desk-indicator"
    static let plist = home.appending(path: "Library/LaunchAgents/\(label).plist")
    static let domain = "gui/\(getuid())"
    static let service = "\(domain)/\(label)"

    static func run(_ path: String, _ args: [String]) throws -> (Int32, String) {
        let process = Process()
        let pipe = Pipe()
        process.executableURL = URL(filePath: path)
        process.arguments = args
        process.standardOutput = pipe
        process.standardError = pipe
        try process.run()
        let output = pipe.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        return (process.terminationStatus, String(decoding: output, as: UTF8.self))
    }

    static func queryJob() throws -> Job {
        let (code, output) = try run("/bin/launchctl", ["print", service])
        if code != 0 {
            guard output.contains("Could not find service"), FileManager.default.fileExists(atPath: plist.path) else {
                throw CommandError.failed(output)
            }
            return Job(loaded: false, pid: nil)
        }
        let pid = output.split(separator: "\n")
            .map { $0.trimmingCharacters(in: .whitespaces) }
            .first(where: { $0.hasPrefix("pid = ") })
            .flatMap { Int32($0.dropFirst(6)) }
        return Job(loaded: true, pid: pid)
    }

    @concurrent static func snapshot() async throws -> (Job, RuntimeStatus?) {
        let job = try queryJob()
        let record = (try? Data(contentsOf: status)).flatMap { try? JSONDecoder().decode(RuntimeStatus.self, from: $0) }
        return (job, record)
    }

    @concurrent static func setRunning(_ running: Bool) async throws {
        let job = try queryJob()
        if running {
            try launch(["enable", service])
            if !job.loaded {
                try launch(["bootstrap", domain, plist.path])
            } else if job.pid == nil {
                try launch(["kickstart", service])
            }
        } else {
            try launch(["disable", service])
            if job.loaded { try launch(["bootout", service]) }
        }
    }

    static func launch(_ args: [String]) throws {
        let (code, text) = try run("/bin/launchctl", args)
        guard code == 0 else { throw CommandError.failed(text) }
    }

    @concurrent static func hookConfiguration(_ provider: String) async throws -> String {
        let python = support.appending(path: "venv/bin/python")
        let script = support.appending(path: "agent_events.py")
        let (code, text) = try run(python.path, ["-B", script.path, "snippet", provider])
        guard code == 0 else { throw CommandError.failed(text) }
        return text
    }

    static func shellPath(_ url: URL) -> String {
        "'" + url.path.replacingOccurrences(of: "'", with: "'\\''") + "'"
    }

    static var example: String {
        "\(shellPath(support.appending(path: "venv/bin/python"))) -B "
            + "\(shellPath(support.appending(path: "agent_events.py"))) report my-agent session-1 working"
    }
}

@Observable final class DeskModel {
    private(set) var job: LocalService.Job?
    private(set) var status: RuntimeStatus?
    private(set) var preferences = Preferences()
    private(set) var changing = false
    private(set) var serviceError: String?
    private(set) var actionError: String?
    private(set) var copied: String?
    private var monitor: Task<Void, Never>?

    var running: Bool { job?.pid != nil }

    var confirmed: Signal? {
        guard status?.connection == "connected" else { return nil }
        return status?.applied
    }

    var serviceTitle: String {
        if serviceError != nil { return "状态读取失败" }
        if running { return "运行中" }
        if job?.loaded == true { return "正在启动" }
        return job == nil ? "正在检查" : "已停止"
    }

    var connectionTitle: String {
        guard running else { return "未连接" }
        switch status?.connection {
        case "connected": return "已连接"
        case "disconnected": return "未连接"
        default: return "正在连接"
        }
    }

    func startMonitoring() {
        guard monitor == nil else { return }
        loadPreferences()
        monitor = Task { [weak self] in
            while !Task.isCancelled {
                await self?.refresh()
                try? await Task.sleep(for: .seconds(1))
            }
        }
    }

    func refresh() async {
        guard !changing else { return }
        do {
            let (job, snapshot) = try await LocalService.snapshot()
            guard !changing else { return }
            self.job = job
            status = snapshot.flatMap { record in
                job.pid == record.pid && Date().timeIntervalSince1970 - record.updatedAt < 22 ? record : nil
            }
            serviceError = nil
        } catch {
            guard !changing else { return }
            job = nil
            status = nil
            serviceError = error.localizedDescription
        }
    }

    func toggleService() {
        guard let job, !changing else { return }
        let target = job.pid == nil
        changing = true
        actionError = nil
        Task {
            do {
                try await LocalService.setRunning(target)
            } catch {
                actionError = error.localizedDescription
            }
            changing = false
            await refresh()
        }
    }

    func setSource(_ key: WritableKeyPath<Preferences, Bool>, enabled: Bool) {
        var updated = preferences
        updated[keyPath: key] = enabled
        do {
            try JSONEncoder().encode(updated).write(to: LocalService.settings, options: .atomic)
            preferences = updated
            actionError = nil
        } catch {
            actionError = error.localizedDescription
        }
    }

    func sourceDetail(_ name: String) -> String {
        let enabled = name == "orca" ? preferences.orca : preferences.hooks
        guard enabled else { return "已关闭" }
        guard running else { return "服务已停止" }
        guard let source = status?.sources[name] else { return "正在检查" }
        switch source.state {
        case "ready":
            let count = source.count ?? 0
            if name == "orca" { return "已读取 \(count) 个本机会话" }
            let names = (source.providers ?? [:]).keys.sorted().map {
                $0 == "codex" ? "Codex CLI" : $0 == "claude" ? "Claude Code" : $0
            }
            return "\(names.joined(separator: "、")) · \(count) 个会话"
        case "waiting": return "等待首个事件"
        case "unavailable": return name == "orca" ? "读取失败，请检查 Orca 是否打开" : "读取本地事件失败"
        default: return "正在更新"
        }
    }

    func copyHook(_ provider: String) {
        Task {
            do {
                let text = try await LocalService.hookConfiguration(provider)
                copy(text, feedback: "已复制配置")
            } catch {
                actionError = error.localizedDescription
            }
        }
    }

    func copy(_ text: String, feedback: String) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(text, forType: .string)
        copied = feedback
        actionError = nil
    }

    private func loadPreferences() {
        guard FileManager.default.fileExists(atPath: LocalService.settings.path) else { return }
        do {
            preferences = try JSONDecoder().decode(Preferences.self, from: Data(contentsOf: LocalService.settings))
        } catch {
            actionError = "无法读取状态来源设置。"
        }
    }
}

struct Dashboard: View {
    let model: DeskModel
    @State private var showingHooks = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                clockPanel
                VStack(spacing: 0) {
                    statusRow("后台服务", detail: model.serviceTitle, icon: "gearshape") {
                        if model.changing {
                            ProgressView().controlSize(.small).accessibilityLabel("正在更新服务")
                        }
                        Button(model.running ? "停止服务" : "启动服务") { model.toggleService() }
                            .buttonStyle(.bordered)
                            .disabled(model.job == nil || model.changing)
                    }
                    Divider().padding(.leading, 34)
                    statusRow("小米手环 8", detail: model.connectionTitle, icon: "applewatch") {
                        if let seconds = model.status?.switchSeconds, model.confirmed != nil {
                            Text("上次切换 \(seconds, format: .number.precision(.fractionLength(1))) 秒")
                                .font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                        }
                    }
                }
                VStack(alignment: .leading, spacing: 12) {
                    Text("状态来源").font(.headline)
                    sourceRow("Orca", key: \.orca, id: "orca")
                    sourceRow("本地 Hook", key: \.hooks, id: "hooks")
                    DisclosureGroup("接入其他 Agent", isExpanded: $showingHooks) {
                        VStack(alignment: .leading, spacing: 10) {
                            Text("把复制的配置合并到 ~/.codex/hooks.json 或 ~/.claude/settings.json。Codex 里用 /hooks 审核并启用。")
                                .foregroundStyle(.secondary)
                                .fixedSize(horizontal: false, vertical: true)
                            HStack {
                                Button("复制 Codex 配置") { model.copyHook("codex") }
                                Button("复制 Claude 配置") { model.copyHook("claude") }
                            }
                            Text("其他工具可用同一个会话标识上报运行、等待、失败和空闲。")
                                .foregroundStyle(.secondary)
                            Button("复制通用上报示例") { model.copy(LocalService.example, feedback: "已复制上报命令") }
                            if let copied = model.copied { Text(copied).font(.caption).foregroundStyle(.secondary) }
                        }
                        .font(.callout)
                        .padding(.top, 8)
                    }
                }
                if let error = model.actionError ?? model.serviceError ?? model.status?.error {
                    Text(error).font(.caption).foregroundStyle(.red).textSelection(.enabled)
                }
            }
            .padding(24)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .frame(minWidth: 480, minHeight: 400)
        .toolbar {
            Button {
                NSWorkspace.shared.open(LocalService.log)
            } label: {
                Label("查看日志", systemImage: "doc.text")
            }
        }
    }

    private var clockPanel: some View {
        HStack(spacing: 18) {
            TimelineView(.periodic(from: .now, by: 1)) { context in
                Text(context.date, format: .dateTime.hour(.twoDigits(amPM: .omitted)).minute(.twoDigits).locale(Locale(identifier: "en_GB")))
                    .font(.system(size: 58, weight: .semibold, design: .monospaced))
                    .contentTransition(.identity)
            }
            Spacer(minLength: 4)
            VStack(alignment: .trailing, spacing: 5) {
                HStack(spacing: 8) {
                    Circle().fill(model.confirmed?.color ?? .gray).frame(width: 13, height: 13)
                        .accessibilityHidden(true)
                    Text(model.confirmed?.title ?? (model.running ? "等待同步" : model.serviceTitle)).font(.headline)
                }
                Text(model.confirmed != nil ? "手环已确认" : "手环状态")
                    .font(.caption).foregroundStyle(.white.opacity(0.66))
            }
        }
        .foregroundStyle(.white)
        .padding(.horizontal, 23)
        .padding(.vertical, 20)
        .background(Color(red: 0.06, green: 0.07, blue: 0.08), in: RoundedRectangle(cornerRadius: 16))
    }

    private func statusRow<Accessory: View>(
        _ title: String, detail: String, icon: String, @ViewBuilder accessory: () -> Accessory
    ) -> some View {
        HStack(spacing: 12) {
            Image(systemName: icon)
                .frame(width: 22).foregroundStyle(.secondary).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 3) {
                Text(title).fontWeight(.medium)
                Text(detail).font(.caption).foregroundStyle(.secondary)
            }
            Spacer(minLength: 12)
            accessory()
        }
        .padding(.vertical, 9)
    }

    private func sourceRow(_ title: String, key: WritableKeyPath<Preferences, Bool>, id: String) -> some View {
        HStack {
            VStack(alignment: .leading, spacing: 3) {
                Text(title)
                Text(model.sourceDetail(id)).font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            Toggle(title, isOn: Binding(
                get: { model.preferences[keyPath: key] },
                set: { model.setSource(key, enabled: $0) }
            ))
            .labelsHidden()
            .toggleStyle(.switch)
            .accessibilityLabel(title)
        }
    }
}

@main struct DeskLightApp: App {
    @State private var model = DeskModel()
    @Environment(\.openWindow) private var openWindow

    var body: some Scene {
        Window("手环状态灯", id: "dashboard") {
            Dashboard(model: model)
                .onAppear { model.startMonitoring() }
        }
        .defaultSize(width: 520, height: 495)
        MenuBarExtra {
            Text(model.confirmed?.title ?? model.serviceTitle)
            Divider()
            Button("打开控制台") {
                openWindow(id: "dashboard")
                NSApp.activate(ignoringOtherApps: true)
            }
            Button(model.running ? "停止服务" : "启动服务") { model.toggleService() }
                .disabled(model.job == nil || model.changing)
            Divider()
            Button("退出手环状态灯") { NSApp.terminate(nil) }
        } label: {
            let symbol = switch model.confirmed {
            case .idle: "circle"
            case .working: "circle.lefthalf.filled"
            case .attention: "exclamationmark.circle.fill"
            case nil: "circle.dotted"
            }
            Label(model.confirmed?.title ?? model.serviceTitle, systemImage: symbol)
                .onAppear { model.startMonitoring() }
        }
    }
}
