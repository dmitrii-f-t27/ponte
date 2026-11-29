import AppKit
import PonteAudio
import PonteCore
import SwiftUI

/// Russian-style number: 1,2 с.
func secondsText(_ value: TimeInterval) -> String {
    value.formatted(.number.precision(.fractionLength(1)).locale(Locale(identifier: "ru_RU"))) + " с"
}

/// Colour for an AppRules.LAT_* code.
func latencyTint(_ code: Int32, palette: ZenPalette) -> Color {
    switch code {
    case AppRules.LAT_GOOD: palette.accent
    case AppRules.LAT_SLOW: palette.gold
    case AppRules.LAT_BAD: palette.danger
    default: palette.text
    }
}

struct StatusChip: View {
    let title: String
    let systemImage: String
    let check: Check
    var level: Float? = nil
    var value: String? = nil
    var valueTint: Color? = nil
    var help: String = ""
    var action: (() -> Void)? = nil
    @Environment(\.zenPalette) private var palette
    @State private var hovering = false

    var body: some View {
        if let action {
            Button(action: action) {
                chipContent(showsChevron: check == .bad || check == .warn)
            }
            .buttonStyle(.plain)
            .onHover { hovering = $0 }
            .accessibilityHint(help)
        } else {
            chipContent(showsChevron: false)
                .accessibilityHint(help)
        }
    }

    private func chipContent(showsChevron: Bool) -> some View {
        HStack(spacing: 5) {
            Image(systemName: systemImage)
                .foregroundStyle(palette.desc)
            Text(title)
                .foregroundStyle(palette.text)
                .lineLimit(1)
                .fixedSize(horizontal: true, vertical: false)
            if let value {
                Text(value)
                    .monospacedDigit()
                    .fontWeight(.semibold)
                    .foregroundStyle(valueTint ?? palette.text)
                    .lineLimit(1)
                    .fixedSize(horizontal: true, vertical: false)
            } else {
                indicator
            }
            if let level, AppRules.showsLevel(light: check.light) {
                LevelMeter(level: level)
            }
            if showsChevron {
                Image(systemName: "chevron.right")
                    .font(.caption2.weight(.semibold))
                    .foregroundStyle(palette.desc)
            }
        }
        .font(.callout)
        .padding(.horizontal, 8)
        .padding(.vertical, 4)
        .background(Capsule().fill(hovering && action != nil ? palette.paneHot : palette.paneRest))
        .overlay(Capsule().strokeBorder(palette.increaseContrast ? palette.rim : Color.clear, lineWidth: 1))
    }

    @ViewBuilder private var indicator: some View {
        switch check {
        case .ok:
            Image(systemName: "checkmark.circle.fill").foregroundStyle(palette.accent)
        case .bad:
            Image(systemName: "xmark.circle.fill").foregroundStyle(palette.danger)
        case .busy:
            ProgressView().controlSize(.mini)
        case .warn:
            Image(systemName: "exclamationmark.circle.fill").foregroundStyle(palette.gold)
        case .unknown:
            Image(systemName: "minus.circle").foregroundStyle(palette.muted)
        }
    }
}

/// A tiny input level bar.
struct LevelMeter: View {
    let level: Float
    @Environment(\.zenPalette) private var palette

    var body: some View {
        let normalized = CGFloat(AudioRules.meterFraction(level: level))
        ZStack(alignment: .leading) {
            Capsule().fill(palette.line)
            Capsule().fill(palette.accent.opacity(0.9)).frame(width: 28 * normalized)
        }
        .frame(width: 28, height: 5)
        .animation(.linear(duration: 0.2), value: normalized)
    }
}

struct BannerView: View {
    let banner: Banner
    var perform: (Banner.Action) -> Void
    var dismiss: () -> Void
    @Environment(\.zenPalette) private var palette

    private var tint: Color {
        switch banner.kind {
        case .error: palette.danger
        case .warning: palette.gold
        case .info: palette.accent
        }
    }

    private var actionInk: Color {
        switch banner.kind {
        case .error: .white
        case .warning: .black
        case .info: palette.accentInk
        }
    }

    private var icon: String {
        switch banner.kind {
        case .error: "exclamationmark.octagon.fill"
        case .warning: "exclamationmark.triangle.fill"
        case .info: "info.circle.fill"
        }
    }

    var body: some View {
        VStack(spacing: 0) {
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                Image(systemName: icon).foregroundStyle(tint)
                Text(banner.text)
                    .foregroundStyle(palette.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
                Spacer(minLength: 8)
                if let action = banner.action, let title = banner.actionTitle {
                    Button(title) { perform(action) }
                        .buttonStyle(ZenActionButtonStyle(tint: tint, ink: actionInk))
                }
                Button(action: dismiss) {
                    Image(systemName: "xmark")
                }
                .buttonStyle(ZenGhostButtonStyle())
                .accessibilityHint("Скрыть")
            }
            .padding(.horizontal, 20)
            .padding(.vertical, 9)
            .background(tint.opacity(0.12))
            ZenHairline(axis: .horizontal)
        }
    }
}

/// One phrase: large translation, calm original underneath, time and latency.
struct LineRow: View {
    let line: ConversationLine
    let isNewest: Bool
    let fontSize: Double
    /// TextRules.MARK_*: a typed line gets a small keyboard next to its time.
    var marker: Int32 = TextRules.MARK_NONE
    var isOutgoing: Bool = false
    @Environment(\.zenPalette) private var palette

    var body: some View {
        if isNewest {
            rowBody
                .padding(.leading, 12)
                .overlay(alignment: .leading) {
                    RoundedRectangle(cornerRadius: 1.5, style: .continuous)
                        .fill(isOutgoing ? palette.accent : palette.text.opacity(0.45))
                        .frame(width: 2.5)
                }
                .padding(.horizontal, 12)
                .padding(.vertical, 10)
                .background(
                    RoundedRectangle(cornerRadius: CGFloat(AppRules.ZEN_RADIUS_CARD), style: .continuous)
                        .fill(palette.paneRest)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: CGFloat(AppRules.ZEN_RADIUS_CARD), style: .continuous)
                        .strokeBorder(palette.increaseContrast ? palette.rim : Color.clear, lineWidth: 1)
                )
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
        } else {
            rowBody
                .padding(.horizontal, 12)
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private var rowBody: some View {
        VStack(alignment: .leading, spacing: 5) {
            switch AppRules.lineState(hasTranslation: !(line.translation ?? "").isEmpty, hasError: line.translationError != nil) {
            case AppRules.LINE_TRANSLATED:
                Text(line.translation ?? "")
                    .font(.system(size: isNewest ? fontSize + 2 : fontSize, weight: isNewest ? .semibold : .regular))
                    .foregroundStyle(isNewest ? palette.text : palette.text.opacity(0.76))
                    .fixedSize(horizontal: false, vertical: true)
            case AppRules.LINE_FAILED:
                Label("Перевод не получен", systemImage: "exclamationmark.triangle")
                    .font(.system(size: max(13, fontSize - 6)))
                    .foregroundStyle(palette.gold)
                    .accessibilityHint(line.translationError ?? "")
            default:
                HStack(spacing: 8) {
                    ProgressView().controlSize(.small)
                    Text("переводится…")
                        .font(.system(size: fontSize - 6))
                        .foregroundStyle(palette.desc)
                }
            }
            Text(line.original)
                .font(.system(size: max(13, fontSize * 0.6)))
                .foregroundStyle(palette.desc)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 4) {
                if marker == TextRules.MARK_KEYBOARD {
                    Image(systemName: "keyboard")
                        .accessibilityLabel("Напечатано")
                        .accessibilityHint("Напечатано, а не сказано голосом")
                }
                Text(line.at, format: .dateTime.hour().minute().second())
                if let latency = line.latency {
                    Text("· \(secondsText(latency))")
                }
            }
            .font(.caption)
            .foregroundStyle(palette.muted)
            .monospacedDigit()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// The scrolling list of one column, with the live volatile line at the bottom.
struct TranscriptList: View {
    let lines: [ConversationLine]
    let partial: String
    let fontSize: Double
    let emptyIcon: String
    let emptyTitle: String
    let emptyText: String
    /// TextRules.MARK_* of each line.
    var marker: (ConversationLine) -> Int32 = { _ in TextRules.MARK_NONE }
    var isOutgoing: Bool = false
    @Environment(\.zenPalette) private var palette

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 18) {
                    ForEach(lines) { line in
                        LineRow(line: line, isNewest: line.id == lines.last?.id, fontSize: fontSize,
                                marker: marker(line), isOutgoing: isOutgoing)
                            .id(line.id)
                    }
                    if !partial.isEmpty {
                        HStack(alignment: .firstTextBaseline, spacing: 8) {
                            Image(systemName: "waveform")
                                .symbolEffect(.variableColor.iterative, options: .repeating)
                                .foregroundStyle(palette.accent)
                            Text(partial)
                                .font(.system(size: max(15, fontSize - 6)))
                                .italic()
                                .foregroundStyle(palette.desc)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        .padding(.horizontal, 12)
                    }
                    Color.clear.frame(height: 1).id("bottom")
                }
                .padding(.horizontal, 18)
                .padding(.vertical, 18)
            }
            .overlay {
                if lines.isEmpty && partial.isEmpty {
                    ContentUnavailableView {
                        Label(emptyTitle, systemImage: emptyIcon)
                            .foregroundStyle(palette.desc)
                    } description: {
                        Text(emptyText)
                            .foregroundStyle(palette.muted)
                    }
                }
            }
            .onChange(of: lines.count) { withAnimation(.easeOut(duration: 0.2)) { proxy.scrollTo("bottom", anchor: .bottom) } }
            .onChange(of: lines.last?.translation) { withAnimation(.easeOut(duration: 0.2)) { proxy.scrollTo("bottom", anchor: .bottom) } }
            .onChange(of: partial) { proxy.scrollTo("bottom", anchor: .bottom) }
        }
    }
}

/// Shell command with a copy button (the owner runs it: it needs an admin password).
struct CommandBox: View {
    let command: String
    @State private var copied = false
    @Environment(\.zenPalette) private var palette

    var body: some View {
        HStack(spacing: 10) {
            Image(systemName: "terminal").foregroundStyle(palette.desc)
            Text(command)
                .font(.system(.body, design: .monospaced))
                .foregroundStyle(palette.text)
                .textSelection(.enabled)
            Spacer(minLength: 8)
            Button {
                NSPasteboard.general.clearContents()
                NSPasteboard.general.setString(command, forType: .string)
                copied = true
                Task {
                    try? await Task.sleep(for: .milliseconds(AppRules.COPIED_FEEDBACK_MS))
                    copied = false
                }
            } label: {
                Label(copied ? "Скопировано" : "Копировать", systemImage: copied ? "checkmark" : "doc.on.doc")
            }
            .buttonStyle(ZenGhostButtonStyle())
        }
        .padding(10)
        .background(RoundedRectangle(cornerRadius: 8, style: .continuous).fill(palette.paneRest))
        .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous).strokeBorder(palette.increaseContrast ? palette.rim : Color.clear, lineWidth: 1))
    }
}

/// Built-in 1-click BlackHole setup or `coreaudiod` reload button used across Wizard, Settings, and Checklist.
struct BlackHoleActionButton: View {
    @Environment(AppModel.self) private var model
    @Environment(\.zenPalette) private var palette

    var body: some View {
        let state = model.blackHoleState
        let action = AppRules.blackHoleAction(state: state, busy: model.reloadingCoreAudio)
        let isReload = state == AppRules.BH_NEEDS_RELOAD
        let title = isReload ? "Перезапустить звук macOS…" : "Установить BlackHole и перезапустить звук…"
        let icon = isReload ? "arrow.clockwise.circle.fill" : "arrow.down.circle.fill"

        if state != AppRules.BH_READY {
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 10) {
                    Button {
                        Task { await model.runBlackHoleSetup() }
                    } label: {
                        Label(title, systemImage: icon)
                    }
                    .buttonStyle(ZenActionButtonStyle())
                    .disabled(action == AppRules.BHA_NONE)

                    if model.reloadingCoreAudio {
                        ProgressView().controlSize(.small)
                        Text("Применяется…")
                            .font(.callout)
                            .foregroundStyle(palette.desc)
                    }
                }
                if let error = model.reloadCoreAudioError {
                    Text(error)
                        .font(.callout)
                        .foregroundStyle(palette.danger)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }
}

/// App icon for a bundle ID, for the source menu.
enum AppIcons {
    @MainActor private static var cache: [String: NSImage] = [:]

    @MainActor static func icon(for bundleID: String) -> NSImage? {
        if let cached = cache[bundleID] { return cached }
        guard let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: bundleID) else { return nil }
        let image = NSWorkspace.shared.icon(forFile: url.path)
        image.size = NSSize(width: 16, height: 16)
        cache[bundleID] = image
        return image
    }
}
