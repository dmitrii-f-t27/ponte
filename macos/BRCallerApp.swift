import AppKit
import AVFoundation
import CoreAudio
import CoreGraphics
import Darwin
import Foundation
import WebKit

#if BRCALLER_STANDALONE
private let IS_BRCALLER = true
private let APP_TITLE = "BR-Caller"
private let APP_VERSION = "0.6.1"
#else
private let IS_BRCALLER = false
private let APP_TITLE = "Ponte"
private let APP_VERSION = "0.6.1"
#endif

/// Native macOS top titlebar drag strip (x >= 84, leaving traffic lights unobstructed on the left).
/// Supports immediate first-click window dragging even when another app (e.g. Google Meet) is active.
final class TitlebarDragStripView: NSView {
    override var mouseDownCanMoveWindow: Bool { true }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool {
        return true
    }

    override func resetCursorRects() {
        addCursorRect(bounds, cursor: .openHand)
    }

    override func mouseDown(with event: NSEvent) {
        if event.clickCount == 2 {
            window?.zoom(nil)
            return
        }
        window?.performDrag(with: event)
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, WKUIDelegate, WKNavigationDelegate, WKScriptMessageHandler {
    private var window: NSWindow!
    private var statusItem: NSStatusItem?
    private var trayPinMenuItem: NSMenuItem?
    private var glassView: NSVisualEffectView!
    private var webView: WKWebView!
    private var dragStripView: TitlebarDragStripView?
    private var localDragMonitor: Any?
    private var globalDragMonitor: Any?
    private var spinner: NSProgressIndicator!
    private var statusLabel: NSTextField!
    private var retryButton: NSButton!
    private var openLogButton: NSButton!
    private var backendProcess: Process?
    private var spawnedBackendByUs = false
    private var activePort: Int = IS_BRCALLER ? 8775 : 8765
    private var lastLogPath: String = ""
    private var pidFilePath: String = ""
    private var isPinnedFloating: Bool = !IS_BRCALLER
    private var pinMenuItem: NSMenuItem?

    private var serverURL: URL {
        let suffix = IS_BRCALLER ? "/?app=brcaller&v=\(APP_VERSION)" : "/?v=\(APP_VERSION)"
        return URL(string: "http://127.0.0.1:\(activePort)\(suffix)")!
    }

    private var audioOutputListenerBlock: AudioObjectPropertyListenerBlock?

    func applicationDidFinishLaunching(_ notification: Notification) {
        if !IS_BRCALLER {
            setupSystemOutputRescue()
            setupStatusBarTray()
        }
        setupMainMenu()
        setupWindow()
        startServicesAndLoadUI()
    }

    /// Original Ponte rule (owner 2026-10-14): macOS system default output must NEVER be BlackHole 2ch
    /// (which is the call's virtual microphone and stalls AudioQueue/AVAudioEngine without a hardware clock).
    /// Automatically moves system output to user's headphones (AirPods/USB/Wired) or MacBook speakers.
    private static func caString(_ id: AudioObjectID, selector: AudioObjectPropertySelector) -> String? {
        var addr = AudioObjectPropertyAddress(
            mSelector: selector,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        var ref: Unmanaged<CFString>?
        var size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
        guard AudioObjectGetPropertyData(id, &addr, 0, nil, &size, &ref) == noErr,
              let cf = ref?.takeUnretainedValue()
        else { return nil }
        return cf as String
    }

    private static func hasOutputStreams(_ id: AudioObjectID) -> Bool {
        var addr = AudioObjectPropertyAddress(
            mSelector: kAudioDevicePropertyStreams,
            mScope: kAudioObjectPropertyScopeOutput,
            mElement: kAudioObjectPropertyElementMain
        )
        var size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(id, &addr, 0, nil, &size) == noErr else { return false }
        return size >= UInt32(MemoryLayout<AudioStreamID>.size)
    }

    private static func hasInputStreams(_ id: AudioObjectID) -> Bool {
        var addr = AudioObjectPropertyAddress(
            mSelector: kAudioDevicePropertyStreams,
            mScope: kAudioObjectPropertyScopeInput,
            mElement: kAudioObjectPropertyElementMain
        )
        var size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(id, &addr, 0, nil, &size) == noErr else { return false }
        return size >= UInt32(MemoryLayout<AudioStreamID>.size)
    }

    private func restoreSystemInputOffBlackHole() {
        var defAddr = AudioObjectPropertyAddress(
            mSelector: kAudioHardwarePropertyDefaultInputDevice,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        var curIn = AudioDeviceID(kAudioObjectUnknown)
        var curSize = UInt32(MemoryLayout<AudioDeviceID>.size)
        guard AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &defAddr, 0, nil, &curSize, &curIn) == noErr,
              curIn != kAudioObjectUnknown
        else { return }

        let curName = (Self.caString(curIn, selector: kAudioObjectPropertyName) ?? "").lowercased()
        let curUID = (Self.caString(curIn, selector: kAudioDevicePropertyDeviceUID) ?? "").lowercased()
        let isVirtual = curName.contains("blackhole") || curUID.contains("blackhole") || curName.contains("ponte") || curUID.contains("ponte")
        guard isVirtual else { return }

        var listAddr = AudioObjectPropertyAddress(
            mSelector: kAudioHardwarePropertyDevices,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        var listSize: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(AudioObjectID(kAudioObjectSystemObject), &listAddr, 0, nil, &listSize) == noErr,
              listSize > 0
        else { return }
        let count = Int(listSize) / MemoryLayout<AudioDeviceID>.size
        var devs = [AudioDeviceID](repeating: 0, count: count)
        guard AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &listAddr, 0, nil, &listSize, &devs) == noErr else { return }

        var builtinMicCandidate: AudioDeviceID?
        var headsetMicCandidate: AudioDeviceID?
        for d in devs where Self.hasInputStreams(d) {
            let n = (Self.caString(d, selector: kAudioObjectPropertyName) ?? "").lowercased()
            let u = (Self.caString(d, selector: kAudioDevicePropertyDeviceUID) ?? "").lowercased()
            if n.contains("blackhole") || u.contains("blackhole") || n.contains("ponte") || u.contains("ponte") || n.contains("iphone") || n.contains("ipad") || n.hasPrefix("ssd") {
                continue
            }
            if u == "builtinmicrophonedevice" || n.contains("macbook") || n.contains("built-in") {
                if builtinMicCandidate == nil { builtinMicCandidate = d }
            } else {
                if headsetMicCandidate == nil { headsetMicCandidate = d }
            }
        }
        guard var target = builtinMicCandidate ?? headsetMicCandidate else { return }
        _ = AudioObjectSetPropertyData(
            AudioObjectID(kAudioObjectSystemObject),
            &defAddr,
            0,
            nil,
            UInt32(MemoryLayout<AudioDeviceID>.size),
            &target
        )
    }

    private func rescueSystemOutputIfBlackHole() {
        var defAddr = AudioObjectPropertyAddress(
            mSelector: kAudioHardwarePropertyDefaultOutputDevice,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        var curOut = AudioDeviceID(kAudioObjectUnknown)
        var curSize = UInt32(MemoryLayout<AudioDeviceID>.size)
        guard AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &defAddr, 0, nil, &curSize, &curOut) == noErr,
              curOut != kAudioObjectUnknown
        else { return }

        let curName = (Self.caString(curOut, selector: kAudioObjectPropertyName) ?? "").lowercased()
        let curUID = (Self.caString(curOut, selector: kAudioDevicePropertyDeviceUID) ?? "").lowercased()
        let needsRescue = curName.contains("blackhole") || curUID.contains("blackhole") || curName.contains("ponte tap") || curUID.contains("ponte.tap")
        guard needsRescue else { return }

        var listAddr = AudioObjectPropertyAddress(
            mSelector: kAudioHardwarePropertyDevices,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        var listSize: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(AudioObjectID(kAudioObjectSystemObject), &listAddr, 0, nil, &listSize) == noErr,
              listSize > 0
        else { return }
        let count = Int(listSize) / MemoryLayout<AudioDeviceID>.size
        var devs = [AudioDeviceID](repeating: 0, count: count)
        guard AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &listAddr, 0, nil, &listSize, &devs) == noErr else { return }

        var headphonesCandidate: AudioDeviceID?
        var builtinSpeakerCandidate: AudioDeviceID?
        for d in devs where Self.hasOutputStreams(d) {
            let n = (Self.caString(d, selector: kAudioObjectPropertyName) ?? "").lowercased()
            let u = (Self.caString(d, selector: kAudioDevicePropertyDeviceUID) ?? "").lowercased()
            if n.contains("blackhole") || u.contains("blackhole") || n.contains("ponte") || u.contains("ponte") || n.contains("iphone") || n.contains("ipad") {
                continue
            }
            if u == "builtinspeakerdevice" || n.contains("speakers") || n.contains("динамик") {
                if builtinSpeakerCandidate == nil { builtinSpeakerCandidate = d }
            } else {
                if headphonesCandidate == nil { headphonesCandidate = d }
            }
        }
        guard var target = headphonesCandidate ?? builtinSpeakerCandidate else { return }
        _ = AudioObjectSetPropertyData(
            AudioObjectID(kAudioObjectSystemObject),
            &defAddr,
            0,
            nil,
            UInt32(MemoryLayout<AudioDeviceID>.size),
            &target
        )
    }

    private func setupSystemOutputRescue() {
        rescueSystemOutputIfBlackHole()
        let block: AudioObjectPropertyListenerBlock = { [weak self] _, _ in
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.15) {
                self?.rescueSystemOutputIfBlackHole()
            }
        }
        self.audioOutputListenerBlock = block
        var defAddr = AudioObjectPropertyAddress(
            mSelector: kAudioHardwarePropertyDefaultOutputDevice,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        AudioObjectAddPropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject), &defAddr, DispatchQueue.main, block)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        // Ponte stays alive in the top macOS menu bar tray so calls continue uninterrupted when hidden!
        return IS_BRCALLER
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag {
            showAndFocusWindow()
        }
        return true
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        if !IS_BRCALLER {
            sender.orderOut(nil)
            return false
        }
        return true
    }

    // MARK: - Top macOS Menu Bar Tray (1-Click Instant Show/Hide + Right-Click Menu)

    private func makeTrayTemplateImage() -> NSImage {
        if #available(macOS 11.0, *),
           let sym = NSImage(systemSymbolName: "waveform.and.mic", accessibilityDescription: "Ponte") {
            let cfg = NSImage.SymbolConfiguration(pointSize: 14.0, weight: .semibold)
            if let configured = sym.withSymbolConfiguration(cfg) {
                configured.isTemplate = true
                return configured
            }
            sym.isTemplate = true
            return sym
        }
        let img = NSImage(size: NSSize(width: 18, height: 18), flipped: false) { rect in
            NSColor.black.setStroke()
            let bars: [(CGFloat, CGFloat)] = [(3, 6), (7, 12), (11, 14), (15, 8)]
            for (x, h) in bars {
                let path = NSBezierPath()
                path.lineWidth = 2.0
                path.lineCapStyle = .round
                let y0 = (rect.height - h) / 2.0
                path.move(to: NSPoint(x: x, y: y0))
                path.line(to: NSPoint(x: x, y: y0 + h))
                path.stroke()
            }
            return true
        }
        img.isTemplate = true
        return img
    }

    private func setupStatusBarTray() {
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        if let btn = item.button {
            btn.image = makeTrayTemplateImage()
            btn.imagePosition = .imageLeading
            btn.title = "P"
            btn.font = NSFont.systemFont(ofSize: 11.5, weight: .bold)
            btn.toolTip = "Ponte — клик: показать/скрыть окно · правый клик: меню"
            btn.target = self
            btn.action = #selector(handleTrayStatusButtonClick(_:))
            btn.sendAction(on: [.leftMouseUp, .rightMouseUp])
        }
        self.statusItem = item
    }

    private func showAndFocusWindow() {
        guard let win = window else { return }
        if NSApp.isHidden {
            NSApp.unhide(nil)
        }
        if win.isMiniaturized {
            win.deminiaturize(nil)
        }
        win.level = isPinnedFloating ? .floating : .normal
        win.makeKeyAndOrderFront(nil)
        win.orderFrontRegardless()
        NSApp.activate(ignoringOtherApps: true)
    }

    @objc private func toggleWindowVisibility() {
        guard let win = window else { return }
        if win.isVisible && !win.isMiniaturized && !NSApp.isHidden {
            win.orderOut(nil)
        } else {
            showAndFocusWindow()
        }
    }

    @objc private func handleTrayStatusButtonClick(_ sender: NSStatusBarButton) {
        guard let ev = NSApp.currentEvent else {
            toggleWindowVisibility()
            return
        }
        let isRightClick = (ev.type == .rightMouseUp) || ev.modifierFlags.contains(.control)
        if isRightClick {
            let menu = buildTrayContextMenu()
            statusItem?.menu = menu
            sender.performClick(nil)
            statusItem?.menu = nil
        } else {
            toggleWindowVisibility()
        }
    }

    private func buildTrayContextMenu() -> NSMenu {
        let menu = NSMenu()
        let isShown = (window?.isVisible == true) && (window?.isMiniaturized == false) && !NSApp.isHidden
        let toggleItem = NSMenuItem(
            title: isShown ? "Скрыть окно Ponte" : "Показать окно Ponte",
            action: #selector(toggleWindowVisibility),
            keyEquivalent: ""
        )
        toggleItem.target = self
        menu.addItem(toggleItem)
        menu.addItem(NSMenuItem.separator())

        let miniItem = NSMenuItem(title: "Мини-плеер у камеры", action: #selector(traySelectMini), keyEquivalent: "1")
        miniItem.target = self
        menu.addItem(miniItem)

        let tripItem = NSMenuItem(title: "Триптих (3 колонки)", action: #selector(traySelectTriptych), keyEquivalent: "2")
        tripItem.target = self
        menu.addItem(tripItem)

        let expItem = NSMenuItem(title: "Полное окно (Код+)", action: #selector(traySelectExpanded), keyEquivalent: "3")
        expItem.target = self
        menu.addItem(expItem)

        menu.addItem(NSMenuItem.separator())
        let pItem = NSMenuItem(title: "Поверх всех окон", action: #selector(menuTogglePin), keyEquivalent: "p")
        pItem.target = self
        pItem.state = isPinnedFloating ? .on : .off
        self.trayPinMenuItem = pItem
        menu.addItem(pItem)

        menu.addItem(NSMenuItem.separator())
        let quitItem = NSMenuItem(
            title: "Полностью выйти из \(APP_TITLE)",
            action: #selector(NSApplication.terminate(_:)),
            keyEquivalent: "q"
        )
        menu.addItem(quitItem)
        return menu
    }

    @objc private func traySelectMini() {
        showAndFocusWindow()
        menuSetMiniMode()
    }

    @objc private func traySelectTriptych() {
        showAndFocusWindow()
        menuSetTriptychMode()
    }

    @objc private func traySelectExpanded() {
        showAndFocusWindow()
        menuSetExpandedMode()
    }

    func applicationWillTerminate(_ notification: Notification) {
        restoreSystemInputOffBlackHole()
        if spawnedBackendByUs, let proc = backendProcess, proc.isRunning {
            proc.terminate()
        }
        if !pidFilePath.isEmpty {
            try? FileManager.default.removeItem(atPath: pidFilePath)
        }
    }

    // MARK: - Native Menu Bar (Cmd+C/V/A/Z/R/Q + Camera HUD Window Modes Cmd+1/2/3/P)

    private func setupMainMenu() {
        let mainMenu = NSMenu()

        let appMenuItem = NSMenuItem()
        mainMenu.addItem(appMenuItem)
        let appMenu = NSMenu()
        appMenu.addItem(
            withTitle: "О программе \(APP_TITLE)",
            action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)),
            keyEquivalent: ""
        )
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(
            withTitle: "Скрыть \(APP_TITLE)",
            action: #selector(NSApplication.hide(_:)),
            keyEquivalent: "h"
        )
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(
            withTitle: "Выйти из \(APP_TITLE)",
            action: #selector(NSApplication.terminate(_:)),
            keyEquivalent: "q"
        )
        appMenuItem.submenu = appMenu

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

        let viewMenuItem = NSMenuItem()
        mainMenu.addItem(viewMenuItem)
        let viewMenu = NSMenu(title: "Вид")
        if !IS_BRCALLER {
            viewMenu.addItem(
                withTitle: "Мастер настройки и проверка каналов…",
                action: #selector(menuOpenSetupWizard),
                keyEquivalent: "0"
            )
            viewMenu.addItem(NSMenuItem.separator())
            viewMenu.addItem(
                withTitle: "Мини-плеер у камеры (Hermes)",
                action: #selector(menuSetMiniMode),
                keyEquivalent: "1"
            )
            viewMenu.addItem(
                withTitle: "Триптих у камеры (3 колонки)",
                action: #selector(menuSetTriptychMode),
                keyEquivalent: "2"
            )
            viewMenu.addItem(
                withTitle: "Полное окно (Собеседование и Код)",
                action: #selector(menuSetExpandedMode),
                keyEquivalent: "3"
            )
            viewMenu.addItem(NSMenuItem.separator())
            let pinItem = NSMenuItem(
                title: "Поверх всех окон (У веб-камеры)",
                action: #selector(menuTogglePin),
                keyEquivalent: "p"
            )
            pinItem.state = isPinnedFloating ? NSControl.StateValue.on : NSControl.StateValue.off
            self.pinMenuItem = pinItem
            viewMenu.addItem(pinItem)
            viewMenu.addItem(NSMenuItem.separator())
        }
        viewMenu.addItem(withTitle: "Обновить интерфейс", action: #selector(reloadWebView), keyEquivalent: "r")
        viewMenuItem.submenu = viewMenu

        NSApp.mainMenu = mainMenu
    }

    @objc private func menuOpenSetupWizard() {
        applyWindowLayout(mode: "wizard", notifyJS: false)
        let js = "window.dispatchEvent(new CustomEvent('ponte-open-wizard'));"
        webView?.evaluateJavaScript(js, completionHandler: nil)
    }

    @objc private func menuSetMiniMode() {
        applyWindowLayout(mode: "mini", notifyJS: true)
    }

    @objc private func menuSetTriptychMode() {
        applyWindowLayout(mode: "triptych", notifyJS: true)
    }

    @objc private func menuSetExpandedMode() {
        applyWindowLayout(mode: "expanded", notifyJS: true)
    }

    @objc private func menuTogglePin() {
        setFloatingPinned(!isPinnedFloating, notifyJS: true)
    }

    @objc private func reloadWebView() {
        let types: Set<String> = [WKWebsiteDataTypeDiskCache, WKWebsiteDataTypeMemoryCache]
        WKWebsiteDataStore.default().removeData(ofTypes: types, modifiedSince: .distantPast) { [weak self] in
            guard let self = self else { return }
            let req = URLRequest(url: self.serverURL, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 15)
            self.webView?.load(req)
        }
    }

    @objc private func handleRetryClicked() {
        retryButton.isHidden = true
        openLogButton.isHidden = true
        spinner.isHidden = false
        spinner.startAnimation(nil)
        statusLabel.stringValue = "Повторный запуск движка \(APP_TITLE)…"
        startServicesAndLoadUI()
    }

    @objc private func handleOpenLogClicked() {
        guard !lastLogPath.isEmpty else { return }
        NSWorkspace.shared.open(URL(fileURLWithPath: lastLogPath))
    }

    // MARK: - Liquid Glass Camera HUD Window + WKWebView Bridge

    private func topCameraFrame(width: CGFloat, height: CGFloat) -> NSRect {
        let screen = window?.screen ?? NSScreen.main ?? NSScreen.screens.first
        guard let visible = screen?.visibleFrame else {
            return NSRect(x: 160, y: 420, width: width, height: height)
        }
        let clampedW = min(width, visible.width - 20)
        let clampedH = min(height, visible.height - 20)
        let x = round(visible.midX - clampedW / 2.0)
        let y = round(visible.maxY - clampedH - 6.0)
        return NSRect(x: x, y: y, width: clampedW, height: clampedH)
    }

    private func applyWindowLayout(mode: String, notifyJS: Bool = false) {
        guard !IS_BRCALLER, window != nil else { return }
        let targetFrame: NSRect
        switch mode {
        case "mini":
            window.minSize = NSSize(width: 580, height: 156)
            targetFrame = topCameraFrame(width: 790, height: 168)
        case "wizard":
            window.minSize = NSSize(width: 880, height: 540)
            targetFrame = topCameraFrame(width: 1120, height: 670)
        case "expanded":
            window.minSize = NSSize(width: 900, height: 540)
            targetFrame = topCameraFrame(width: 1220, height: 760)
        default:
            window.minSize = NSSize(width: 880, height: 390)
            targetFrame = topCameraFrame(width: 1180, height: 480)
        }
        window.setFrame(targetFrame, display: true, animate: true)
        if notifyJS {
            let js = "window.dispatchEvent(new CustomEvent('ponte-native-layout', { detail: { mode: '\(mode)' } }));"
            webView?.evaluateJavaScript(js, completionHandler: nil)
        }
    }

    private func stopInteractiveWindowDrag() {
        if let m = localDragMonitor {
            NSEvent.removeMonitor(m)
            localDragMonitor = nil
        }
        if let g = globalDragMonitor {
            NSEvent.removeMonitor(g)
            globalDragMonitor = nil
        }
    }

    private func beginInteractiveWindowDrag() {
        guard window != nil else { return }
        if (NSEvent.pressedMouseButtons & 1) == 0 {
            stopInteractiveWindowDrag()
            return
        }
        if let ev = NSApp.currentEvent, ev.type == .leftMouseDown || ev.type == .leftMouseDragged {
            window.performDrag(with: ev)
            return
        }
        stopInteractiveWindowDrag()
        let startMouse = NSEvent.mouseLocation
        let startOrigin = window.frame.origin

        let updatePos: () -> Void = { [weak self] in
            guard let self = self, let win = self.window else { return }
            if (NSEvent.pressedMouseButtons & 1) == 0 {
                self.stopInteractiveWindowDrag()
                return
            }
            let cur = NSEvent.mouseLocation
            let nextOrigin = NSPoint(
                x: round(startOrigin.x + (cur.x - startMouse.x)),
                y: round(startOrigin.y + (cur.y - startMouse.y))
            )
            win.setFrameOrigin(nextOrigin)
        }

        localDragMonitor = NSEvent.addLocalMonitorForEvents(matching: [.leftMouseDragged, .leftMouseUp]) { [weak self] ev in
            if ev.type == .leftMouseUp || (NSEvent.pressedMouseButtons & 1) == 0 {
                self?.stopInteractiveWindowDrag()
            } else {
                updatePos()
            }
            return ev
        }
        globalDragMonitor = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDragged, .leftMouseUp]) { [weak self] ev in
            if ev.type == .leftMouseUp || (NSEvent.pressedMouseButtons & 1) == 0 {
                self?.stopInteractiveWindowDrag()
            } else {
                updatePos()
            }
        }
    }

    private func setFloatingPinned(_ pinned: Bool, notifyJS: Bool = false) {
        isPinnedFloating = pinned
        window?.level = pinned ? .floating : .normal
        pinMenuItem?.state = pinned ? .on : .off
        trayPinMenuItem?.state = pinned ? .on : .off
        if notifyJS {
            let flag = pinned ? "true" : "false"
            let js = "window.dispatchEvent(new CustomEvent('ponte-native-pin', { detail: { pinned: \(flag) } }));"
            webView?.evaluateJavaScript(js, completionHandler: nil)
        }
    }

    private func setNativeGlassTheme(_ theme: String) {
        guard glassView != nil else { return }
        if theme == "light" {
            window.appearance = NSAppearance(named: .aqua)
            glassView.appearance = NSAppearance(named: .aqua)
            glassView.material = .popover
        } else {
            window.appearance = NSAppearance(named: .darkAqua)
            glassView.appearance = NSAppearance(named: .darkAqua)
            glassView.material = .hudWindow
        }
    }

    private func currentMicPermissionCode() -> String {
        switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .authorized: return "granted"
        case .denied, .restricted: return "denied"
        case .notDetermined: return "not_asked"
        @unknown default: return "unknown"
        }
    }

    private func sendNativePermissionsToJS() {
        let mic = currentMicPermissionCode()
        let screen = CGPreflightScreenCaptureAccess() ? "true" : "false"
        let js = "window.dispatchEvent(new CustomEvent('ponte-native-permissions', { detail: { mic: '\(mic)', screen: \(screen) } }));"
        webView?.evaluateJavaScript(js, completionHandler: nil)
    }

    private func openSafePrivacyAnchor(_ anchor: String) {
        let allowed: Set<String> = ["Privacy_Microphone", "Privacy_ScreenCapture", "Privacy_Accessibility"]
        guard allowed.contains(anchor),
              let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?\(anchor)")
        else { return }
        NSWorkspace.shared.open(url)
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.name == "ponteWindow",
              let body = message.body as? [String: Any],
              let action = body["action"] as? String
        else { return }

        DispatchQueue.main.async { [weak self] in
            guard let self = self else { return }
            switch action {
            case "setLayout":
                if let mode = body["mode"] as? String {
                    self.applyWindowLayout(mode: mode, notifyJS: false)
                }
            case "setPinned":
                if let pinned = body["pinned"] as? Bool {
                    self.setFloatingPinned(pinned, notifyJS: false)
                }
            case "snapToCamera":
                let cur = self.window.frame
                let snapped = self.topCameraFrame(width: cur.width, height: cur.height)
                self.window.setFrame(snapped, display: true, animate: true)
            case "setTheme":
                if let theme = body["theme"] as? String {
                    self.setNativeGlassTheme(theme)
                }
            case "startDrag":
                self.beginInteractiveWindowDrag()
            case "hideToTray":
                self.window.orderOut(nil)
            case "checkPermissions":
                self.sendNativePermissionsToJS()
            case "requestMicPermission":
                AVCaptureDevice.requestAccess(for: .audio) { [weak self] _ in
                    DispatchQueue.main.async {
                        self?.sendNativePermissionsToJS()
                    }
                }
            case "requestScreenPermission":
                DispatchQueue.global(qos: .userInitiated).async { [weak self] in
                    _ = CGRequestScreenCaptureAccess()
                    DispatchQueue.main.async {
                        self?.sendNativePermissionsToJS()
                    }
                }
            case "openPrivacy":
                if let anchor = body["anchor"] as? String {
                    self.openSafePrivacyAnchor(anchor)
                }
            default:
                break
            }
        }
    }

    private func setupWindow() {
        if IS_BRCALLER {
            let porcelain = NSColor(calibratedRed: 230 / 255.0, green: 233 / 255.0, blue: 239 / 255.0, alpha: 1.0)
            window = NSWindow(
                contentRect: NSRect(x: 0, y: 0, width: 1240, height: 840),
                styleMask: [.titled, .closable, .miniaturizable, .resizable],
                backing: .buffered,
                defer: false
            )
            window.minSize = NSSize(width: 900, height: 620)
            window.isReleasedWhenClosed = false
            window.title = "BR-Caller \(APP_VERSION) — Ternara Studio"
            window.backgroundColor = porcelain
            window.center()
        } else {
            let initialRect = topCameraFrame(width: 1180, height: 480)
            window = NSWindow(
                contentRect: initialRect,
                styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
                backing: .buffered,
                defer: false
            )
            window.minSize = NSSize(width: 880, height: 390)
            window.isReleasedWhenClosed = false
            window.title = "Ponte \(APP_VERSION) — T · Translator"
            window.titleVisibility = .hidden
            window.titlebarAppearsTransparent = true
            window.isOpaque = false
            window.backgroundColor = .clear
            window.hasShadow = true
            window.appearance = NSAppearance(named: .darkAqua)
            window.level = .floating
            window.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
            window.setFrame(initialRect, display: true)
        }

        glassView = NSVisualEffectView(frame: window.contentView!.bounds)
        glassView.autoresizingMask = [.width, .height]
        glassView.blendingMode = .behindWindow
        glassView.state = .active
        glassView.material = IS_BRCALLER ? .windowBackground : .hudWindow
        if !IS_BRCALLER {
            glassView.appearance = NSAppearance(named: .darkAqua)
            glassView.wantsLayer = true
            glassView.layer?.borderWidth = 1.0
            glassView.layer?.borderColor = NSColor(calibratedWhite: 1.0, alpha: 0.13).cgColor
        }

        let userController = WKUserContentController()
        userController.add(self, name: "ponteWindow")

        let cfg = WKWebViewConfiguration()
        cfg.userContentController = userController
        cfg.mediaTypesRequiringUserActionForPlayback = []
        webView = WKWebView(frame: glassView.bounds, configuration: cfg)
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

        statusLabel = NSTextField(wrappingLabelWithString: "Запуск голосового движка \(APP_TITLE)…")
        statusLabel.font = NSFont.systemFont(ofSize: 13.5, weight: .medium)
        statusLabel.textColor = IS_BRCALLER
            ? NSColor(calibratedRed: 43 / 255.0, green: 49 / 255.0, blue: 59 / 255.0, alpha: 1.0)
            : NSColor(calibratedWhite: 0.92, alpha: 0.92)
        statusLabel.alignment = .center
        statusLabel.maximumNumberOfLines = 10
        statusLabel.preferredMaxLayoutWidth = 640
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
        stack.spacing = 12
        stack.translatesAutoresizingMaskIntoConstraints = false

        glassView.addSubview(stack)
        glassView.addSubview(webView)
        if !IS_BRCALLER {
            let stripHeight: CGFloat = 30.0
            let leftTrafficLightsInset: CGFloat = 80.0
            let strip = TitlebarDragStripView(
                frame: NSRect(
                    x: leftTrafficLightsInset,
                    y: glassView.bounds.height - stripHeight,
                    width: max(0, glassView.bounds.width - leftTrafficLightsInset),
                    height: stripHeight
                )
            )
            strip.autoresizingMask = [.width, .minYMargin]
            glassView.addSubview(strip)
            self.dragStripView = strip
        }
        NSLayoutConstraint.activate([
            stack.centerXAnchor.constraint(equalTo: glassView.centerXAnchor),
            stack.centerYAnchor.constraint(equalTo: glassView.centerYAnchor),
            statusLabel.widthAnchor.constraint(lessThanOrEqualToConstant: 640),
        ])

        window.delegate = self
        window.contentView = glassView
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

    private func checkBackendHealth(port: Int, requireCurrentVersion: Bool = false) -> Bool {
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
               text.contains("\"status\":\"ok\"")
            {
                if !requireCurrentVersion || text.contains("\"\(APP_VERSION)\"") {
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
        let range = IS_BRCALLER ? (8775 ... 8795) : (8765 ... 8784)
        for candidate in range {
            if isTCPPortFree(candidate) {
                return candidate
            }
        }
        return IS_BRCALLER ? 8775 : 8765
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
        let fm = FileManager.default
        if let custom = ProcessInfo.processInfo.environment["PONTE_WORKSPACE_ROOT"],
           !custom.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        {
            return custom
        }
        let base = fm.urls(for: .applicationSupportDirectory, in: .userDomainMask).first!
        if IS_BRCALLER {
            return base.appendingPathComponent("BRCaller", isDirectory: true).path
        }
        let legacyPonte = base.appendingPathComponent("Ponte", isDirectory: true).path
        if fm.fileExists(atPath: legacyPonte + "/.venv/bin/python"),
           !fm.fileExists(atPath: legacyPonte + "/PonteCamera")
        {
            return legacyPonte
        }
        return base.appendingPathComponent("PonteTranslator", isDirectory: true).path
    }

    private func cleanupStaleStandaloneProcesses(at root: String) {
        let personaKey = IS_BRCALLER ? "brcaller" : "ponte"
        let pidFile = root + "/.cache/logs/\(personaKey)_app.pid"
        self.pidFilePath = pidFile
        if let rawPid = try? String(contentsOfFile: pidFile, encoding: .utf8).trimmingCharacters(in: .whitespacesAndNewlines),
           let oldPid = Int32(rawPid),
           oldPid > 1
        {
            // Verify PID still belongs to our python br_caller process before signalling
            let psProc = Process()
            psProc.executableURL = URL(fileURLWithPath: "/bin/ps")
            psProc.arguments = ["-p", "\(oldPid)", "-o", "command="]
            let pipe = Pipe()
            psProc.standardOutput = pipe
            try? psProc.run()
            psProc.waitUntilExit()
            let cmdStr = String(data: pipe.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
            if cmdStr.contains("br_caller") {
                Darwin.kill(oldPid, SIGTERM)
                Thread.sleep(forTimeInterval: 0.25)
            }
            try? FileManager.default.removeItem(atPath: pidFile)
        }

        let patterns = IS_BRCALLER
            ? ["Application Support/BRCaller/.venv"]
            : ["Application Support/PonteTranslator/.venv", "Application Support/Ponte/.venv"]
        for pat in patterns {
            let killProc = Process()
            killProc.executableURL = URL(fileURLWithPath: "/usr/bin/pkill")
            killProc.arguments = ["-f", "--", pat]
            try? killProc.run()
            killProc.waitUntilExit()
        }
        Thread.sleep(forTimeInterval: 0.15)
    }

    private func bootstrapStandaloneWorkspaceIfNeeded(at targetPath: String) {
        let fm = FileManager.default
        if let custom = ProcessInfo.processInfo.environment["PONTE_WORKSPACE_ROOT"], !custom.isEmpty, targetPath == custom {
            return
        }

        guard let bundledAppDir = Bundle.main.resourceURL?.appendingPathComponent("app").path,
              fm.fileExists(atPath: bundledAppDir + "/pyproject.toml")
        else { return }

        try? fm.createDirectory(atPath: targetPath + "/.cache/logs", withIntermediateDirectories: true)
        try? fm.removeItem(atPath: targetPath + "/web/dist")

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
        let sentinel = targetPath + "/.venv/.ponte_\(APP_VERSION)_installed"
        if fm.fileExists(atPath: venvPython) && fm.fileExists(atPath: sentinel) {
            return
        }
        if fm.fileExists(atPath: venvPython) {
            let checkImport = Process()
            checkImport.executableURL = URL(fileURLWithPath: venvPython)
            checkImport.arguments = ["-c", "import fastapi, uvicorn, kokoro_onnx"]
            try? checkImport.run()
            checkImport.waitUntilExit()
            if checkImport.terminationStatus == 0 {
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
            self.statusLabel.stringValue = "Первичная установка компонентов \(APP_TITLE) \(APP_VERSION) (занимает 2–5 мин только при первом запуске)…"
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
                    self.statusLabel.stringValue = "Первичная установка \(APP_TITLE) \(APP_VERSION)…\n\(tailLine)"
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

            if self.spawnedBackendByUs, self.checkBackendHealth(port: self.activePort, requireCurrentVersion: true) {
                DispatchQueue.main.async { self.presentWebUI() }
                return
            }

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

            let root = self.resolveWorkspaceRoot()
            self.cleanupStaleStandaloneProcesses(at: root)
            self.bootstrapStandaloneWorkspaceIfNeeded(at: root)

            let pythonPath = root + "/.venv/bin/python"
            let bootLog = root + "/.cache/logs/bootstrap.log"
            guard FileManager.default.fileExists(atPath: pythonPath) else {
                let tail = self.readTail(of: bootLog, maxLines: 4)
                let details = tail.isEmpty ? "" : "\n\n\(tail)"
                self.showFailure(
                    "Не удалось подготовить Python-окружение \(APP_TITLE).\nПроверьте подключение к интернету и нажмите «Повторить запуск».\(details)",
                    logPath: bootLog
                )
                return
            }

            let chosenPort = self.pickAvailablePort()
            self.activePort = chosenPort
            let personaArg = IS_BRCALLER ? "brcaller" : "ponte"

            DispatchQueue.main.async {
                self.statusLabel.stringValue = "Запуск \(APP_TITLE) \(APP_VERSION) (порт \(chosenPort))…"
            }

            let proc = Process()
            proc.executableURL = URL(fileURLWithPath: pythonPath)
            proc.currentDirectoryURL = URL(fileURLWithPath: root)
            proc.arguments = ["-m", "br_caller", "ui", "--persona", personaArg, "--host", "127.0.0.1", "--port", "\(chosenPort)", "--no-open"]
            var env = ProcessInfo.processInfo.environment
            env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:\(NSHomeDirectory())/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
            env["HF_HOME"] = root + "/.cache/huggingface"
            env["HUGGINGFACE_HUB_CACHE"] = root + "/.cache/huggingface/hub"
            env["PYTHONUNBUFFERED"] = "1"
            if let execDir = Bundle.main.executableURL?.deletingLastPathComponent() {
                let bundledProbe = execDir.appendingPathComponent("AudioProbe").path
                if FileManager.default.fileExists(atPath: bundledProbe) {
                    env["PONTE_AUDIO_PROBE"] = bundledProbe
                }
                let bundledOCR = execDir.appendingPathComponent("ScreenOCR").path
                if FileManager.default.fileExists(atPath: bundledOCR) {
                    env["PONTE_SCREEN_OCR"] = bundledOCR
                }
            }
            proc.environment = env

            let logDir = root + "/.cache/logs"
            try? FileManager.default.createDirectory(atPath: logDir, withIntermediateDirectories: true)
            let logName = IS_BRCALLER ? "brcaller_app_server.log" : "native_app_server.log"
            let logPath = logDir + "/" + logName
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
                if !self.pidFilePath.isEmpty {
                    try? "\(proc.processIdentifier)\n".write(toFile: self.pidFilePath, atomically: true, encoding: .utf8)
                }
            } catch {
                self.showFailure(
                    "Ошибка запуска сервера \(APP_TITLE): \(error.localizedDescription)",
                    logPath: logPath
                )
                return
            }

            for step in 0 ..< 360 {
                if self.checkBackendHealth(port: chosenPort) {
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
                            ? "Инициализация \(APP_TITLE) (\(elapsed) сек)…"
                            : "Инициализация \(APP_TITLE) (\(elapsed) сек)…\n\(tail)"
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
        let types: Set<String> = [WKWebsiteDataTypeDiskCache, WKWebsiteDataTypeMemoryCache]
        WKWebsiteDataStore.default().removeData(ofTypes: types, modifiedSince: .distantPast) { [weak self] in
            guard let self = self else { return }
            let req = URLRequest(url: self.serverURL, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 15)
            self.webView.load(req)
        }
    }

    // MARK: - WKUIDelegate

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
