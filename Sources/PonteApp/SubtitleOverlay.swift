import AppKit
import PonteCore
import SwiftUI

/// Floating subtitles over the call window: non-activating, always on top,
/// translucent, draggable, on every Space (also next to full-screen apps).
@MainActor
final class SubtitleOverlayController {
    private let model: AppModel
    private var panel: NSPanel?

    init(model: AppModel) { self.model = model }

    func show() {
        if panel == nil { panel = makePanel() }
        updateAppearance(model.zenPalette.isDark)
        panel?.orderFrontRegardless()
    }

    func hide() { panel?.orderOut(nil) }

    func updateAppearance(_ isDark: Bool) {
        panel?.appearance = NSAppearance(named: isDark ? .darkAqua : .aqua)
    }

    private func makePanel() -> NSPanel {
        let panel = SubtitlePanel(contentRect: NSRect(x: 0, y: 0, width: 760, height: 130),
                                  styleMask: [.borderless, .nonactivatingPanel, .resizable],
                                  backing: .buffered, defer: false)
        panel.title = "Субтитры Ponte"
        panel.isFloatingPanel = true
        panel.level = .statusBar
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]
        panel.hidesOnDeactivate = false
        panel.becomesKeyOnlyIfNeeded = true
        panel.isMovableByWindowBackground = true
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = true
        panel.appearance = NSAppearance(named: model.zenPalette.isDark ? .darkAqua : .aqua)
        panel.minSize = NSSize(width: 360, height: 90)

        let root = SubtitleOverlayView(onClose: { [weak model] in model?.overlayVisible = false })
            .environment(model)
            .zenTheme(model.zenPalette)
        let host = NSHostingView(rootView: root)
        host.sizingOptions = []
        panel.contentView = host

        if !panel.setFrameUsingName("PonteSubtitles"), let screen = NSScreen.main {
            let frame = screen.visibleFrame
            panel.setFrameOrigin(NSPoint(x: frame.midX - 380, y: frame.minY + 60))
        }
        panel.setFrameAutosaveName("PonteSubtitles")
        return panel
    }
}

private final class SubtitlePanel: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

/// Behind-window blur, so the call shows through.
struct VisualEffectBackground: NSViewRepresentable {
    var material: NSVisualEffectView.Material = .hudWindow
    var isDark: Bool? = nil

    func makeNSView(context: Context) -> NSVisualEffectView {
        let view = NSVisualEffectView()
        view.material = material
        view.blendingMode = .behindWindow
        view.state = .active
        if let isDark {
            view.appearance = NSAppearance(named: isDark ? .darkAqua : .aqua)
        }
        return view
    }

    func updateNSView(_ view: NSVisualEffectView, context: Context) {
        view.material = material
        if let isDark {
            view.appearance = NSAppearance(named: isDark ? .darkAqua : .aqua)
        }
    }
}

struct SubtitleOverlayView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.zenPalette) private var palette
    var onClose: () -> Void
    @State private var hovering = false
    @State private var panelHeight: CGFloat = 130

    /// The last incoming translations; how many is AppRules.overlayLineCount.
    private var lastTwo: [ConversationLine] {
        let translated = model.incomingLines.filter { !($0.translation ?? "").isEmpty }
        let count = AppRules.overlayLineCount(available: Int32(translated.count), panelHeight: Int32(panelHeight),
                                              fontSize: Int32(model.fontSize))
        return Array(translated.suffix(Int(count)))
    }

    var body: some View {
        let palette = model.zenPalette
        ZStack(alignment: .topTrailing) {
            VStack(alignment: .leading, spacing: 8) {
                if lastTwo.isEmpty {
                    Text(model.isRunning ? "Ponte слушает собеседников…" : "Здесь появятся субтитры. Нажмите «Старт» в Ponte.")
                        .font(.system(size: 20, weight: .medium))
                        .foregroundStyle(palette.desc)
                } else {
                    ForEach(Array(lastTwo.enumerated()), id: \.element.id) { index, line in
                        let newest = index == lastTwo.count - 1
                        Text(line.translation ?? "")
                            .font(.system(size: newest ? model.fontSize + 4 : model.fontSize - 2,
                                          weight: newest ? .semibold : .regular))
                            .foregroundStyle(newest ? palette.text : palette.desc)
                            .lineLimit(3)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                if !model.incomingPartial.isEmpty {
                    Text(model.incomingPartial)
                        .font(.system(size: 15))
                        .italic()
                        .foregroundStyle(palette.accent)
                        .lineLimit(1)
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottomLeading)
            .padding(.horizontal, 22)
            .padding(.vertical, 16)

            if hovering {
                Button(action: onClose) {
                    Image(systemName: "xmark.circle.fill")
                        .font(.system(size: 16))
                        .foregroundStyle(palette.desc)
                }
                .buttonStyle(.plain)
                .accessibilityHint("Скрыть субтитры")
                .padding(10)
            }
        }
        .background {
            ZStack {
                VisualEffectBackground(material: .underWindowBackground, isDark: palette.isDark)
                palette.backBottom.opacity(palette.reduceTransparency ? 1.0 : (palette.isDark ? 0.68 : 0.84))
            }
        }
        .clipShape(RoundedRectangle(cornerRadius: CGFloat(AppRules.ZEN_RADIUS_OVERLAY), style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: CGFloat(AppRules.ZEN_RADIUS_OVERLAY), style: .continuous)
                .strokeBorder(palette.rim, lineWidth: 1)
        )
        .zenTheme(palette)
        .gesture(WindowDragGesture())
        .onHover { hovering = $0 }
        .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { panelHeight = $0 }
        .animation(.easeOut(duration: 0.2), value: lastTwo.map(\.id))
    }
}
