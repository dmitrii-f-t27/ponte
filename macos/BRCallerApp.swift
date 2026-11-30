import AppKit
import AVFoundation
import Foundation
import WebKit

final class AppDelegate: NSObject, NSApplicationDelegate, WKUIDelegate, WKNavigationDelegate {
    private var window: NSWindow!
    private var webView: WKWebView!
    private var statusLabel: NSTextField!
    private var backendProcess: Process?
    private var spawnedBackendByUs = false
    private let serverURL = URL(string: "http://127.0.0.1:8765")!
    private let healthURL = URL(string: "http://127.0.0.1:8765/health")!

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
        window.title = "Ponte 0.2.0 — Ternara Studio (EN · PT-BR · ES · RU)"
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

        statusLabel = NSTextField(labelWithString: "Запуск голосового движка Ponte…")
        statusLabel.font = NSFont.systemFont(ofSize: 15, weight: .semibold)
        statusLabel.textColor = NSColor(calibratedRed: 43 / 255.0, green: 49 / 255.0, blue: 59 / 255.0, alpha: 1.0)
        statusLabel.alignment = .center
        statusLabel.translatesAutoresizingMaskIntoConstraints = false

        container.addSubview(statusLabel)
        container.addSubview(webView)
        NSLayoutConstraint.activate([
            statusLabel.centerXAnchor.constraint(equalTo: container.centerXAnchor),
            statusLabel.centerYAnchor.constraint(equalTo: container.centerYAnchor),
            statusLabel.widthAnchor.constraint(lessThanOrEqualToConstant: 620),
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

    private func resolveWorkspaceRoot() -> String {
        let primary = "/Volumes/SSDD/PROGS/br-caller"
        if FileManager.default.fileExists(atPath: primary + "/.venv/bin/br-caller") {
            return primary
        }
        let appSupport = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first!
            .appendingPathComponent("Ponte", isDirectory: true)
        return appSupport.path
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

        let venvCli = targetPath + "/.venv/bin/br-caller"
        if fm.fileExists(atPath: venvCli) { return }

        DispatchQueue.main.async {
            self.statusLabel.stringValue = "Первичная установка локального окружения Ponte 0.2.0 (1–2 мин)…"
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
        """
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/zsh")
        p.arguments = ["-c", copyScript]
        let bootLog = targetPath + "/.cache/logs/bootstrap.log"
        fm.createFile(atPath: bootLog, contents: nil)
        if let fh = FileHandle(forWritingAtPath: bootLog) {
            p.standardOutput = fh
            p.standardError = fh
        }
        try? p.run()
        p.waitUntilExit()
    }

    private func startServicesAndLoadUI() {
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            guard let self = self else { return }

            // 1. Fast path: server is already warm
            if self.checkHTTP(self.healthURL) {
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
                } else if FileManager.default.fileExists(atPath: "/usr/local/bin/ollama") {
                    let oll = Process()
                    oll.executableURL = URL(fileURLWithPath: "/usr/local/bin/ollama")
                    oll.arguments = ["serve"]
                    try? oll.run()
                }
            }

            // 3. Resolve & start br-caller backend server
            let root = self.resolveWorkspaceRoot()
            self.bootstrapStandaloneWorkspaceIfNeeded(at: root)

            let cliPath = root + "/.venv/bin/br-caller"
            guard FileManager.default.fileExists(atPath: cliPath) else {
                DispatchQueue.main.async {
                    self.statusLabel.stringValue = "Не удалось подготовить окружение Ponte (\(root)/.cache/logs/bootstrap.log). Проверьте подключение к интернету для первичной загрузки зависимостей."
                }
                return
            }

            DispatchQueue.main.async {
                self.statusLabel.stringValue = "Запуск голосового движка (Kokoro TTS + Pipecat)…"
            }

            let proc = Process()
            proc.executableURL = URL(fileURLWithPath: cliPath)
            proc.currentDirectoryURL = URL(fileURLWithPath: root)
            proc.arguments = ["ui", "--host", "127.0.0.1", "--port", "8765", "--no-open"]
            var env = ProcessInfo.processInfo.environment
            env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:\(NSHomeDirectory())/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
            env["HF_HOME"] = root + "/.cache/huggingface"
            env["HUGGINGFACE_HUB_CACHE"] = root + "/.cache/huggingface/hub"
            proc.environment = env

            let logDir = root + "/.cache/logs"
            try? FileManager.default.createDirectory(atPath: logDir, withIntermediateDirectories: true)
            let logPath = logDir + "/native_app_server.log"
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
                DispatchQueue.main.async {
                    self.statusLabel.stringValue = "Ошибка запуска сервера: \(error.localizedDescription)"
                }
                return
            }

            for _ in 0 ..< 60 {
                if self.checkHTTP(self.healthURL) {
                    DispatchQueue.main.async { self.presentWebUI() }
                    return
                }
                Thread.sleep(forTimeInterval: 0.5)
            }

            DispatchQueue.main.async {
                self.statusLabel.stringValue = "Сервер не ответил за 30 сек. Проверьте лог: \(logPath)"
            }
        }
    }

    private func presentWebUI() {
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
