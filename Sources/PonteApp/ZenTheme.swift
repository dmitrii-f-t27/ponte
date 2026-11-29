import AppKit
import SwiftUI

extension Color {
    /// Creates an sRGB colour from a packed `0xRRGGBB` value returned by `AppRules.themeRGB`.
    init(t27RGB rgb: Int64, opacity: Double = 1.0) {
        let clamped = rgb & 0xFF_FFFF
        let r = Double((clamped >> 16) & 0xFF) / 255.0
        let g = Double((clamped >> 8) & 0xFF) / 255.0
        let b = Double(clamped & 0xFF) / 255.0
        self.init(.sRGB, red: r, green: g, blue: b, opacity: opacity)
    }
}

/// Canonical `t27os` colour & glass palette built strictly from `AppRules` (`Specs/ui_rules.t27`).
struct ZenPalette: Equatable, Sendable {
    let themeCode: Int32
    let isDark: Bool
    let reduceTransparency: Bool
    let increaseContrast: Bool

    let bg: Color
    let backTop: Color
    let backBottom: Color
    let text: Color
    let desc: Color
    let muted: Color
    let accent: Color
    let accentDark: Color
    let accentInk: Color
    let gold: Color
    let danger: Color
    let border: Color
    let cardBorder: Color

    let windowTintAlpha: Double
    let headerFillAlpha: Double
    let paneRestAlpha: Double
    let paneHotAlpha: Double
    let lineAlpha: Double
    let rimAlpha: Double

    init(themeCode: Int32, reduceTransparency: Bool, increaseContrast: Bool) {
        let resolved = themeCode == AppRules.THEME_LIGHT ? AppRules.THEME_LIGHT : AppRules.THEME_DARK
        self.themeCode = resolved
        isDark = resolved != AppRules.THEME_LIGHT
        self.reduceTransparency = reduceTransparency
        self.increaseContrast = increaseContrast

        bg = Color(t27RGB: AppRules.themeRGB(theme: resolved, role: AppRules.ROLE_BG))
        backTop = Color(t27RGB: AppRules.themeRGB(theme: resolved, role: AppRules.ROLE_BACK_TOP))
        backBottom = Color(t27RGB: AppRules.themeRGB(theme: resolved, role: AppRules.ROLE_BACK_BOT))
        text = Color(t27RGB: AppRules.themeRGB(theme: resolved, role: AppRules.ROLE_TEXT))
        desc = Color(t27RGB: AppRules.themeRGB(theme: resolved, role: AppRules.ROLE_DESC))
        muted = Color(t27RGB: AppRules.themeRGB(theme: resolved, role: AppRules.ROLE_MUTED))
        accent = Color(t27RGB: AppRules.themeRGB(theme: resolved, role: AppRules.ROLE_ACCENT))
        accentDark = Color(t27RGB: AppRules.themeRGB(theme: resolved, role: AppRules.ROLE_ACCENT_DARK))
        accentInk = Color(t27RGB: AppRules.themeRGB(theme: resolved, role: AppRules.ROLE_ACCENT_INK))
        gold = Color(t27RGB: AppRules.themeRGB(theme: resolved, role: AppRules.ROLE_GOLD))
        danger = Color(t27RGB: AppRules.themeRGB(theme: resolved, role: AppRules.ROLE_DANGER))
        border = Color(t27RGB: AppRules.themeRGB(theme: resolved, role: AppRules.ROLE_BORDER))
        cardBorder = Color(t27RGB: AppRules.themeRGB(theme: resolved, role: AppRules.ROLE_CARD_BORDER))

        func alpha(_ role: Int32) -> Double {
            Double(AppRules.themeAlphaPermille(theme: resolved, alphaRole: role,
                                                 reduceTransparency: reduceTransparency,
                                                 increaseContrast: increaseContrast)) / 1000.0
        }
        windowTintAlpha = alpha(AppRules.ALPHA_WINDOW_TINT)
        headerFillAlpha = alpha(AppRules.ALPHA_HEADER_FILL)
        paneRestAlpha = alpha(AppRules.ALPHA_PANE_REST)
        paneHotAlpha = alpha(AppRules.ALPHA_PANE_HOT)
        lineAlpha = alpha(AppRules.ALPHA_LINE)
        rimAlpha = alpha(AppRules.ALPHA_RIM)
    }

    var paneRest: Color { (isDark ? Color.white : Color.black).opacity(paneRestAlpha) }
    var paneHot: Color { (isDark ? Color.white : Color.black).opacity(paneHotAlpha) }
    var headerFill: Color { backTop.opacity(headerFillAlpha) }
    var line: Color { (isDark ? Color.white : Color.black).opacity(lineAlpha) }
    var rim: Color { (isDark ? Color.white : Color.black).opacity(rimAlpha) }
}

private struct ZenPaletteKey: EnvironmentKey {
    static let defaultValue = ZenPalette(themeCode: AppRules.DEFAULT_THEME,
                                         reduceTransparency: false,
                                         increaseContrast: false)
}

extension EnvironmentValues {
    var zenPalette: ZenPalette {
        get { self[ZenPaletteKey.self] }
        set { self[ZenPaletteKey.self] = newValue }
    }
}

extension View {
    func zenTheme(_ palette: ZenPalette) -> some View {
        environment(\.zenPalette, palette)
            .preferredColorScheme(palette.isDark ? .dark : .light)
            .tint(palette.accent)
    }
}

/// Behind-window matte blur paired with the `t27os` vertical tone gradient (`win_material.t27`).
struct ZenWindowBackground: View {
    @Environment(\.zenPalette) private var palette

    var body: some View {
        ZStack {
            VisualEffectBackground(material: .underWindowBackground, isDark: palette.isDark)
            LinearGradient(
                colors: [
                    palette.backTop.opacity(palette.windowTintAlpha),
                    palette.backBottom.opacity(palette.windowTintAlpha),
                ],
                startPoint: .top,
                endPoint: .bottom
            )
        }
    }
}

/// Makes the unified macOS titlebar blend cleanly into `ZenWindowBackground` without stealing drag behavior.
struct ZenWindowConfigurator: NSViewRepresentable {
    let isDark: Bool

    func makeNSView(context: Context) -> NSView {
        let view = NSView()
        DispatchQueue.main.async { [weak view] in
            Self.configure(view?.window, isDark: isDark)
        }
        return view
    }

    func updateNSView(_ view: NSView, context: Context) {
        Self.configure(view.window, isDark: isDark)
    }

    private static func configure(_ window: NSWindow?, isDark: Bool) {
        guard let window else { return }
        window.titlebarAppearsTransparent = true
        window.appearance = NSAppearance(named: isDark ? .darkAqua : .aqua)
    }
}

/// Crisp `1pt` Zen separator driven by `palette.line`.
struct ZenHairline: View {
    var axis: Axis = .horizontal
    @Environment(\.zenPalette) private var palette

    var body: some View {
        Rectangle()
            .fill(palette.line)
            .frame(width: axis == .vertical ? 1 : nil,
                   height: axis == .horizontal ? 1 : nil)
    }
}

/// Horizontal wrapping layout so status chips never squeeze mid-word or overflow horizontally.
struct ZenFlowLayout: Layout {
    var spacing: CGFloat = 6
    var lineSpacing: CGFloat = 6

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let maxWidth = proposal.width ?? .greatestFiniteMagnitude
        return arrange(maxWidth: maxWidth, subviews: subviews).size
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        let layout = arrange(maxWidth: bounds.width, subviews: subviews)
        for (index, subview) in subviews.enumerated() where index < layout.frames.count {
            let frame = layout.frames[index]
            subview.place(at: CGPoint(x: bounds.minX + frame.minX, y: bounds.minY + frame.minY),
                          proposal: ProposedViewSize(frame.size))
        }
    }

    private func arrange(maxWidth: CGFloat, subviews: Subviews) -> (size: CGSize, frames: [CGRect]) {
        struct Placed {
            var rect: CGRect
            var row: Int
        }
        var items: [Placed] = []
        var rowHeights: [CGFloat] = []
        var x: CGFloat = 0
        var y: CGFloat = 0
        var lineHeight: CGFloat = 0
        var row = 0
        var totalWidth: CGFloat = 0

        for subview in subviews {
            let size = subview.sizeThatFits(.unspecified)
            if x > 0, x + size.width > maxWidth {
                rowHeights.append(lineHeight)
                x = 0
                y += lineHeight + lineSpacing
                lineHeight = 0
                row += 1
            }
            items.append(Placed(rect: CGRect(origin: CGPoint(x: x, y: y), size: size), row: row))
            lineHeight = max(lineHeight, size.height)
            totalWidth = max(totalWidth, x + size.width)
            x += size.width + spacing
        }
        rowHeights.append(lineHeight)

        let frames = items.map { item -> CGRect in
            let rowH = rowHeights[item.row]
            let centeredY = item.rect.minY + (rowH - item.rect.height) / 2
            return CGRect(x: item.rect.minX, y: centeredY, width: item.rect.width, height: item.rect.height)
        }
        let totalHeight = y + lineHeight
        let resolvedWidth = maxWidth.isFinite ? maxWidth : totalWidth
        return (CGSize(width: resolvedWidth, height: totalHeight), frames)
    }
}

/// Primary Zen CTA («Старт», «Сказать», «Начать», «Далее»): `t27os` emerald accent + calibrated ink.
struct ZenActionButtonStyle: ButtonStyle {
    var tint: Color? = nil
    var ink: Color? = nil
    @Environment(\.zenPalette) private var palette
    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.controlSize) private var controlSize
    @State private var hovering = false

    func makeBody(configuration: Configuration) -> some View {
        let fill = tint ?? palette.accent
        let labelInk = ink ?? (tint == nil ? palette.accentInk : Color.white)
        let horizontal: CGFloat = controlSize == .large ? 15 : 12
        let vertical: CGFloat = controlSize == .large ? 8 : 5
        configuration.label
            .fontWeight(.semibold)
            .foregroundStyle(labelInk)
            .padding(.horizontal, horizontal)
            .padding(.vertical, vertical)
            .background(
                RoundedRectangle(cornerRadius: CGFloat(AppRules.ZEN_RADIUS_CONTROL) + 1, style: .continuous)
                    .fill(fill.opacity(configuration.isPressed ? 0.85 : (hovering && isEnabled ? 0.94 : 1.0)))
            )
            .overlay(
                RoundedRectangle(cornerRadius: CGFloat(AppRules.ZEN_RADIUS_CONTROL) + 1, style: .continuous)
                    .strokeBorder(palette.increaseContrast ? palette.rim : Color.clear, lineWidth: 1)
            )
            .brightness(hovering && isEnabled && !configuration.isPressed ? (palette.isDark ? 0.05 : -0.04) : 0)
            .opacity(isEnabled ? 1.0 : 0.42)
            .onHover { hovering = $0 }
    }
}

/// Zen Ghost control (`glass_window.t27`): transparent at rest, soft `paneHot` fill on hover, zero outline box.
struct ZenGhostButtonStyle: ButtonStyle {
    var destructive = false
    @Environment(\.zenPalette) private var palette
    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.controlSize) private var controlSize
    @State private var hovering = false

    func makeBody(configuration: Configuration) -> some View {
        let horizontal: CGFloat = controlSize == .large ? 11 : 7
        let vertical: CGFloat = controlSize == .large ? 7 : 4
        let baseFG: Color = destructive ? palette.danger : (hovering || configuration.isPressed ? palette.text : palette.desc)
        configuration.label
            .lineLimit(1)
            .fixedSize(horizontal: true, vertical: false)
            .foregroundStyle(baseFG)
            .padding(.horizontal, horizontal)
            .padding(.vertical, vertical)
            .background(
                RoundedRectangle(cornerRadius: CGFloat(AppRules.ZEN_RADIUS_CONTROL), style: .continuous)
                    .fill(configuration.isPressed || hovering ? palette.paneHot : Color.clear)
            )
            .overlay(
                RoundedRectangle(cornerRadius: CGFloat(AppRules.ZEN_RADIUS_CONTROL), style: .continuous)
                    .strokeBorder(palette.increaseContrast ? palette.rim : Color.clear, lineWidth: 1)
            )
            .opacity(isEnabled ? 1.0 : 0.42)
            .contentShape(RoundedRectangle(cornerRadius: CGFloat(AppRules.ZEN_RADIUS_CONTROL), style: .continuous))
            .onHover { hovering = $0 }
    }
}

/// Zen quiet toggle pill: no box at rest, soft `paneHot` on hover, soft accent tint when ON.
struct ZenPillToggleStyle: ToggleStyle {
    var activeColor: Color? = nil
    @Environment(\.zenPalette) private var palette
    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.controlSize) private var controlSize
    @State private var hovering = false

    func makeBody(configuration: Configuration) -> some View {
        let accentColor = activeColor ?? palette.accent
        let horizontal: CGFloat = controlSize == .large ? 11 : 7
        let vertical: CGFloat = controlSize == .large ? 7 : 4
        Button {
            configuration.isOn.toggle()
        } label: {
            configuration.label
                .lineLimit(1)
                .fixedSize(horizontal: true, vertical: false)
                .foregroundStyle(configuration.isOn ? accentColor : (hovering ? palette.text : palette.desc))
                .padding(.horizontal, horizontal)
                .padding(.vertical, vertical)
                .background(
                    RoundedRectangle(cornerRadius: CGFloat(AppRules.ZEN_RADIUS_CONTROL), style: .continuous)
                        .fill(configuration.isOn
                              ? accentColor.opacity(0.16)
                              : (hovering ? palette.paneHot : palette.paneRest))
                )
                .overlay(
                    RoundedRectangle(cornerRadius: CGFloat(AppRules.ZEN_RADIUS_CONTROL), style: .continuous)
                        .strokeBorder(configuration.isOn
                                      ? accentColor.opacity(palette.increaseContrast ? 0.85 : 0.35)
                                      : (palette.increaseContrast ? palette.rim : Color.clear),
                                      lineWidth: 1)
                )
        }
        .buttonStyle(.plain)
        .opacity(isEnabled ? 1.0 : 0.45)
        .onHover { hovering = $0 }
    }
}

/// Toolbar `ThemePill` button: flips Dark/Light visibly in one click (`Specs/ui_rules.t27`).
struct ZenThemePillButton: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        let iconCode = AppRules.themePillIcon(pref: model.themePref.rawValue, resolvedTheme: model.resolvedThemeCode)
        let symbol = iconCode == AppRules.ICON_SUN ? "sun.max.fill" : "moon.stars.fill"
        let hint = model.resolvedThemeCode == AppRules.THEME_LIGHT
            ? "Светлая тема (Paper) — нажать, чтобы включить тёмную (T27)"
            : "Тёмная тема (T27) — нажать, чтобы включить светлую (Paper)"
        Button {
            model.cycleTheme()
        } label: {
            Label("Тема", systemImage: symbol)
        }
        .accessibilityHint(hint)
    }
}
