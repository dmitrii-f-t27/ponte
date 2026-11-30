import AppKit
import AVFoundation
import Darwin
import Foundation
import WebKit

final class AppDelegate: NSObject, NSApplicationDelegate, WKUIDelegate, WKNavigationDelegate {
    private var window: NSWindow!
    private var webView: WKWebView!
    private var spinner: NSProgressIndicator!
    private var statusLabel: NSTextField!
    private var retryButton: NSButton!
    private var openLogButton: NSButton!
    private var backendProcess: Process?
    private var spawnedBackendByUs = false
    private var activePort: Int = 8765
    private var lastLogPath: String = ""

    private var serverURL: URL {
        URL(string: "http://127.0.0.1:\(activePort)")!
    }

    private var healthURL: URL {
        URL(string: "http://127.0.0.1:\(activePort)/health")!
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        setupMainMenu()
        setupWindow()
        startServicesAndLoadUI()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        return true
    }

    func applicationWillTerminate(_ notification: Notification) {
        if spawnedBackendByUs, let proc = backendProcess, proc.isRunning {
            proc.terminate()
        }
    }

    // MARK: - Native Menu Bar (enables Cmd+C / Cmd+V / Cmd+A / Cmd+Z / Cmd+R / Cmd+Q)

    private func setupMainMenu() {
        let mainMenu = NSMenu()

        // App menu
        let appMenuItem = NSMenuItem()
        mainMenu.addItem(appMenuItem)
        let appMenu = NSMenu()
        appMenu.addItem(
            withTitle: "О программе Ponte",
            action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)),
            keyEquivalent: ""
        )
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(
            withTitle: "Скрыть Ponte",
            action: #selector(NSApplication.hide(_:)),
            keyEquivalent: "h"
        )
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(
            withTitle: "Выйти из Ponte",
            action: #selector(NSApplication.terminate(_:)),
            keyEquivalent: "q"
        )
        appMenuItem.submenu = appMenu

        // Edit menu (essential for WKWebView clipboard & text editing shortcuts)
        let editMenuItem = NSMenuItem()
        mainMenu.addItem(editMenuItem)
        let editMenu = NSMenu(title: "Правка")
        editMenu.addItem(withTitle: "Отменить", action: Selector(("undo:")), keyEquivalent: "z")
        editMenu.addItem(withTitle: "Повторить", action: Selector(("redo:")), keyEquivalent: "Z")
        editMenu.addItem(NSMenuItem.separator())
        editMenu.addItem(withTitle: "Вырезать", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "Копировать", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "Вставить", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "Выбрать всё", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editMenuItem.submenu = editMenu

        // View menu
        let viewMenuItem = NSMenuItem()
        mainMenu.addItem(viewMenuItem)
        let viewMenu = NSMenu(title: "Вид")
        viewMenu.addItem(withTitle: "Обновить страницу", action: #selector(reloadWebView), keyEquivalent: "r")
        viewMenuItem.submenu = viewMenu

        NSApp.mainMenu = mainMenu
    }

    @objc private func reloadWebView() {
        webView?.load(URLRequest(url: serverURL))
    }

    @objc private func handleRetryClicked() {
        retryButton.isHidden = true
        openLogButton.isHidden = true
        spinner.isHidden = false
        spinner.startAnimation(nil)
        statusLabel.stringValue = "Повторный запуск голосового движка Ponte…"
        startServicesAndLoadUI()
    }

    @objc private func handleOpenLogClicked() {
        guard !lastLogPath.isEmpty else { return }
        NSWorkspace.shared.open(URL(fileURLWithPath: lastLogPath))
    }

    // MARK: - Neumorphic Native Window + WKWebView

    private func setupWindow() {
        let porcelain = NSColor(calibratedRed: 230 / 255.0, green: 233 / 255.0, blue: 239 / 255.0, alpha: 1.0)

        window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1280, height: 860),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.minSize = NSSize(width: 920, height: 640)
        window.title = "Ponte 0.3.0 — Ternara Studio (EN · PT-BR · ES · RU)"
        window.backgroundColor = porcelain
        window.center()

        let container = NSView(frame: window.contentView!.bounds)
        container.autoresizingMask = [.width, .height]
        container.wantsLayer = true
        container.layer?.backgroundColor = porcelain.cgColor

        let cfg = WKWebViewConfiguration()
        cfg.mediaTypesRequiringUserActionForPlayback = []
        webView = WKWebView(frame: container.bounds, configuration: cfg)
        webView.autoresizingMask = [.width, .height]
        webView.uiDelegate = self
        webView.navigationDelegate = self
        webView.setValue(false, forKey: "drawsBackground")
        webView.isHidden = true

        spinner = NSProgressIndicator()
        spinner.style = .spinning
        spinner.controlSize = .regular
        spinner.translatesAutoresizingMaskIntoConstraints = false
        spinner.startAnimation(nil)

        statusLabel = NSTextField(wrappingLabelWithString: "Запуск голосового движка Ponte…")
        statusLabel.font = NSFont.systemFont(ofSize: 14, weight: .medium)
        statusLabel.textColor = NSColor(calibratedRed: 43 / 255.0, green: 49 / 255.0, blue: 59 / 255.0, alpha: 1.0)
        statusLabel.alignment = .center
        statusLabel.maximumNumberOfLines = 12
        statusLabel.preferredMaxLayoutWidth = 680
        statusLabel.translatesAutoresizingMaskIntoConstraints = false

        retryButton = NSButton(title: "Повторить запуск", target: self, action: #selector(handleRetryClicked))
        retryButton.bezelStyle = .rounded
        retryButton.isHidden = true
        retryButton.translatesAutoresizingMaskIntoConstraints = false

        openLogButton = NSButton(title: "Открыть лог", target: self, action: #selector(handleOpenLogClicked))
        openLogButton.bezelStyle = .rounded
        openLogButton.isHidden = true
        openLogButton.translatesAutoresizingMaskIntoConstraints = false

        let btnRow = NSStackView(views: [retryButton, openLogButton])
        btnRow.orientation = .horizontal
        btnRow.spacing = 12
        btnRow.translatesAutoresizingMaskIntoConstraints = false

        let stack = NSStackView(views: [spinner, statusLabel, btnRow])
        stack.orientation = .vertical
        stack.alignment = .centerX
        stack.spacing = 14
        stack.translatesAutoresizingMaskIntoConstraints = false

        container.addSubview(stack)
        container.addSubview(webView)
        NSLayoutConstraint.activate([
            stack.centerXAnchor.constraint(equalTo: container.centerXAnchor),
            stack.centerYAnchor.constraint(equalTo: container.centerYAnchor),
            statusLabel.widthAnchor.constraint(lessThanOrEqualToConstant: 680),
        ])

        window.contentView = container
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    // MARK: - Automatic Multi-Service Supervisor

    private func checkHTTP(_ url: URL, timeout: TimeInterval = 1.2) -> Bool {
        var req = URLRequest(url: url, timeoutInterval: timeout)
        req.httpMethod = "GET"
        let sem = DispatchSemaphore(value: 0)
        var ok = false
        URLSession.shared.dataTask(with: req) { _, resp, _ in
            if let http = resp as? HTTPURLResponse, (200 ..< 300).contains(http.statusCode) {
                ok = true
            }
            sem.signal()
        }.resume()
        _ = sem.wait(timeout: .now() + timeout + 0.3)
        return ok
    }

    private func checkPonteHealth(port: Int, requireCurrentVersion: Bool = false) -> Bool {
        guard let url = URL(string: "http://127.0.0.1:\(port)/health") else { return false }
        var req = URLRequest(url: url, timeoutInterval: 1.2)
        req.httpMethod = "GET"
        let sem = DispatchSemaphore(value: 0)
        var matched = false
        URLSession.shared.dataTask(with: req) { data, resp, _ in
            if let http = resp as? HTTPURLResponse,
               (200 ..< 300).contains(http.statusCode),
               let data = data,
               let text = String(data: data, encoding: .utf8),
               text.contains("\"Ponte\"")
            {
                if !requireCurrentVersion || text.contains("\"0.3.0\"") {
                    matched = true
                }
            }
            sem.signal()
        }.resume()
        _ = sem.wait(timeout: .now() + 1.5)
        return matched
    }

    private func isTCPPortFree(_ port: Int) -> Bool {
        let fd = Darwin.socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else { return false }
        defer { Darwin.close(fd) }

        var reuse: Int32 = 1
        Darwin.setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &reuse, socklen_t(MemoryLayout<Int32>.size))

        var addr = sockaddr_in()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = in_port_t(UInt16(port).bigEndian)
        addr.sin_addr.s_addr = Darwin.inet_addr("127.0.0.1")

        let bindRes = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                Darwin.bind(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        return bindRes == 0
    }

    private func pickAvailablePort() -> Int {
        for candidate in 8765 ... 8785 {
            if isTCPPortFree(candidate) {
                return candidate
            }
        }
        return 8765
    }

    private func readTail(of path: String, maxLines: Int = 6) -> String {
        guard let content = try? String(contentsOfFile: path, encoding: .utf8) else { return "" }
        let lines = content
            .components(separatedBy: .newlines)
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
        return lines.suffix(maxLines).joined(separator: "\n")
    }

    private func resolveWorkspaceRoot() -> String {
        let primary = "/Volumes/SSDD/PROGS/br-caller"
        if FileManager.default.fileExists(atPath: primary + "/.venv/bin/python") {
            return primary
        }
        let appSupport = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first!
            .appendingPathComponent("Ponte", isDirectory: true)
        return appSupport.path
    }

    private func cleanupStaleStandaloneProcesses(at root: String) {
        for pattern in ["br-caller ui", "-m br_caller ui", "Application Support/Ponte/.venv"] {
            let killProc = Process()
            killProc.executableURL = URL(fileURLWithPath: "/usr/bin/pkill")
            killProc.arguments = ["-f", pattern]
            try? killProc.run()
            killProc.waitUntilExit()
        }
        Thread.sleep(forTimeInterval: 0.25)
    }

    private func bootstrapStandaloneWorkspaceIfNeeded(at targetPath: String) {
        let fm = FileManager.default
        let primary = "/Volumes/SSDD/PROGS/br-caller"
        if targetPath == primary { return }

        guard let bundledAppDir = Bundle.main.resourceURL?.appendingPathComponent("app").path,
              fm.fileExists(atPath: bundledAppDir + "/pyproject.toml")
        else { return }

        try? fm.createDirectory(atPath: targetPath + "/.cache/logs", withIntermediateDirectories: true)

        // Always keep bundled app code & compiled web UI synced across upgrades while preserving user data
        let syncProc = Process()
        syncProc.executableURL = URL(fileURLWithPath: "/usr/bin/rsync")
        syncProc.arguments = [
            "-a",
            "--exclude=.venv",
            "--exclude=.cache",
            "--exclude=calls",
            "--exclude=samples/voices",
            "--exclude=.env",
            bundledAppDir + "/",
            targetPath + "/",
        ]
        try? syncProc.run()
        syncProc.waitUntilExit()

        let venvPython = targetPath + "/.venv/bin/python"
        let sentinel = targetPath + "/.venv/.ponte_deps_installed"
        if fm.fileExists(atPath: venvPython) && fm.fileExists(atPath: sentinel) {
            return
        }
        // Also accept pre-existing complete venv from 0.2.0 if br_caller is already importable
        if fm.fileExists(atPath: venvPython) {
            let checkImport = Process()
            checkImport.executableURL = URL(fileURLWithPath: venvPython)
            checkImport.arguments = ["-c", "import fastapi, uvicorn, kokoro_onnx"]
            try? checkImport.run()
            checkImport.waitUntilExit()
            if checkImport.terminationStatus == 0 {
                // Update editable package metadata quickly without re-downloading wheels
                let quickSync = Process()
                quickSync.executableURL = URL(fileURLWithPath: "/bin/zsh")
                quickSync.arguments = [
                    "-c",
                    "export PATH=\"/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:\(targetPath)/.cache/bin:/usr/bin:/bin\"; cd \"\(targetPath)\" && (command -v uv >/dev/null 2>&1 && uv pip install --python .venv/bin/python -e . --no-deps || .venv/bin/pip install -e . --no-deps) >/dev/null 2>&1 || true",
                ]
                try? quickSync.run()
                quickSync.waitUntilExit()
                fm.createFile(atPath: sentinel, contents: Data("ok".utf8))
                return
            }
        }

        let bootLog = targetPath + "/.cache/logs/bootstrap.log"
        self.lastLogPath = bootLog
        DispatchQueue.main.async {
            self.statusLabel.stringValue = "Первичная установка компонентов Ponte 0.2.1 (занимает 2–5 мин только при самом первом запуске)…"
        }

        let copyScript = """
        set -e
        export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:\(targetPath)/.cache/bin:/usr/bin:/bin"
        cd "\(targetPath)" || exit 1
        if ! command -v uv >/dev/null 2>&1; then
          mkdir -p "\(targetPath)/.cache/bin"
          curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR="\(targetPath)/.cache/bin" sh >/dev/null 2>&1 || true
        fi
        if command -v uv >/dev/null 2>&1; then
          uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -e .
        else
          PY_BIN=""
          for cand in python3.12 python3.13 python3.11 /opt/homebrew/bin/python3 /usr/local/bin/python3 python3; do
            if command -v "$cand" >/dev/null 2>&1 && "$cand" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
              PY_BIN="$cand"
              break
            fi
          done
          if [ -z "$PY_BIN" ]; then
            echo "Python >= 3.11 or uv required" >&2
            exit 1
          fi
          "$PY_BIN" -m venv .venv && .venv/bin/pip install -U pip && .venv/bin/pip install -e .
        fi
        touch "\(sentinel)"
        """
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/zsh")
        p.arguments = ["-c", copyScript]
        fm.createFile(atPath: bootLog, contents: nil)
        if let fh = FileHandle(forWritingAtPath: bootLog) {
            p.standardOutput = fh
            p.standardError = fh
        }
        try? p.run()
        while p.isRunning {
            let tailLine = self.readTail(of: bootLog, maxLines: 1)
            if !tailLine.isEmpty {
                DispatchQueue.main.async {
                    self.statusLabel.stringValue = "Первичная установка Ponte 0.2.1 (только при первом запуске)…\n\(tailLine)"
                }
            }
            Thread.sleep(forTimeInterval: 1.0)
        }
    }

    private func showFailure(_ message: String, logPath: String) {
        self.lastLogPath = logPath
        DispatchQueue.main.async {
            self.spinner.stopAnimation(nil)
            self.spinner.isHidden = true
            self.statusLabel.stringValue = message
            self.retryButton.isHidden = false
            self.openLogButton.isHidden = logPath.isEmpty
        }
    }

    private func startServicesAndLoadUI() {
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            guard let self = self else { return }

            // 1. Always spawn backend as a direct child of Ponte.app so macOS TCC attributes
            //    Core Audio Process Tap & Microphone permissions to app.ponte.translator.
            if self.spawnedBackendByUs, self.checkPonteHealth(port: self.activePort, requireCurrentVersion: true) {
                DispatchQueue.main.async { self.presentWebUI() }
                return
            }

            // 2. Ensure Ollama is running in background if installed
            if let ollamaURL = URL(string: "http://127.0.0.1:11434/api/tags"), !self.checkHTTP(ollamaURL) {
                DispatchQueue.main.async {
                    self.statusLabel.stringValue = "Запуск локального LLM-сервера Ollama…"
                }
                if FileManager.default.fileExists(atPath: "/Applications/Ollama.app") {
                    let openProc = Process()
                    openProc.executableURL = URL(fileURLWithPath: "/usr/bin/open")
                    openProc.arguments = ["-g", "-a", "/Applications/Ollama.app"]
                    try? openProc.run()
                } else if FileManager.default.fileExists(atPath: "/opt/homebrew/bin/ollama") {
                    let oll = Process()
                    oll.executableURL = URL(fileURLWithPath: "/opt/homebrew/bin/ollama")
                    oll.arguments = ["serve"]
                    try? oll.run()
                } else if FileManager.default.fileExists(atPath: "/usr/local/bin/ollama") {
                    let oll = Process()
                    oll.executableURL = URL(fileURLWithPath: "/usr/local/bin/ollama")
                    oll.arguments = ["serve"]
                    try? oll.run()
                }
            }

            // 3. Resolve & bootstrap workspace, cleaning any stale standalone backend
            let root = self.resolveWorkspaceRoot()
            self.cleanupStaleStandaloneProcesses(at: root)
            self.bootstrapStandaloneWorkspaceIfNeeded(at: root)

            let pythonPath = root + "/.venv/bin/python"
            let bootLog = root + "/.cache/logs/bootstrap.log"
            guard FileManager.default.fileExists(atPath: pythonPath) else {
                let tail = self.readTail(of: bootLog, maxLines: 4)
                let details = tail.isEmpty ? "" : "\n\n\(tail)"
                self.showFailure(
                    "Не удалось подготовить Python-окружение Ponte.\nПроверьте подключение к интернету и нажмите «Повторить запуск».\(details)",
                    logPath: bootLog
                )
                return
            }

            let chosenPort = self.pickAvailablePort()
            self.activePort = chosenPort

            DispatchQueue.main.async {
                self.statusLabel.stringValue = "Открытие студии Ponte 0.3.0 (порт \(chosenPort))…"
            }

            let proc = Process()
            proc.executableURL = URL(fileURLWithPath: pythonPath)
            proc.currentDirectoryURL = URL(fileURLWithPath: root)
            proc.arguments = ["-m", "br_caller", "ui", "--host", "127.0.0.1", "--port", "\(chosenPort)", "--no-open"]
            var env = ProcessInfo.processInfo.environment
            env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:\(NSHomeDirectory())/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
            env["HF_HOME"] = root + "/.cache/huggingface"
            env["HUGGINGFACE_HUB_CACHE"] = root + "/.cache/huggingface/hub"
            env["PYTHONUNBUFFERED"] = "1"
            if let bundledProbe = Bundle.main.executableURL?.deletingLastPathComponent().appendingPathComponent("AudioProbe").path,
               FileManager.default.fileExists(atPath: bundledProbe)
            {
                env["PONTE_AUDIO_PROBE"] = bundledProbe
            }
            proc.environment = env

            let logDir = root + "/.cache/logs"
            try? FileManager.default.createDirectory(atPath: logDir, withIntermediateDirectories: true)
            let logPath = logDir + "/native_app_server.log"
            self.lastLogPath = logPath
            FileManager.default.createFile(atPath: logPath, contents: nil)
            if let fh = FileHandle(forWritingAtPath: logPath) {
                fh.seekToEndOfFile()
                proc.standardOutput = fh
                proc.standardError = fh
            }

            do {
                try proc.run()
                self.backendProcess = proc
                self.spawnedBackendByUs = true
            } catch {
                self.showFailure(
                    "Ошибка запуска сервера Ponte: \(error.localizedDescription)",
                    logPath: logPath
                )
                return
            }

            // Poll up to 180s while process is alive (with non-blocking lifespan it answers in ~0.5–2s)
            for step in 0 ..< 360 {
                if self.checkPonteHealth(port: chosenPort) {
                    DispatchQueue.main.async { self.presentWebUI() }
                    return
                }
                if !proc.isRunning {
                    let tail = self.readTail(of: logPath, maxLines: 6)
                    let details = tail.isEmpty ? "" : "\n\n\(tail)"
                    self.showFailure(
                        "Голосовой сервер завершился при старте (код \(proc.terminationStatus)).\(details)",
                        logPath: logPath
                    )
                    return
                }
                if step > 0 && step % 6 == 0 {
                    let tail = self.readTail(of: logPath, maxLines: 1)
                    let elapsed = step / 2
                    DispatchQueue.main.async {
                        self.statusLabel.stringValue = tail.isEmpty
                            ? "Инициализация компонентов Ponte (\(elapsed) сек)…"
                            : "Инициализация компонентов Ponte (\(elapsed) сек)…\n\(tail)"
                    }
                }
                Thread.sleep(forTimeInterval: 0.5)
            }

            let tail = self.readTail(of: logPath, maxLines: 5)
            self.showFailure(
                "Сервер не ответил за 180 сек.\nЛог: \(logPath)\n\n\(tail)",
                logPath: logPath
            )
        }
    }

    private func presentWebUI() {
        spinner.stopAnimation(nil)
        spinner.isHidden = true
        retryButton.isHidden = true
        openLogButton.isHidden = true
        statusLabel.isHidden = true
        webView.isHidden = false
        webView.load(URLRequest(url: serverURL))
    }

    // MARK: - WKUIDelegate (Microphone Capture & File Upload Support)

    func webView(
        _ webView: WKWebView,
        requestMediaCapturePermissionFor origin: WKSecurityOrigin,
        initiatedByFrame frame: WKFrameInfo,
        type: WKMediaCaptureType,
        decisionHandler: @escaping (WKPermissionDecision) -> Void
    ) {
        if origin.host == "127.0.0.1" || origin.host == "localhost" {
            AVCaptureDevice.requestAccess(for: .audio) { granted in
                DispatchQueue.main.async {
                    decisionHandler(granted ? .grant : .deny)
                }
            }
        } else {
            decisionHandler(.prompt)
        }
    }

    func webView(
        _ webView: WKWebView,
        runOpenPanelWith parameters: WKOpenPanelParameters,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping ([URL]?) -> Void
    ) {
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.beginSheetModal(for: window) { response in
            completionHandler(response == .OK ? panel.urls : nil)
        }
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.regular)
let delegate = AppDelegate()
app.delegate = delegate
app.run()
