import PonteAudio
import PonteCore
import PonteSpeech
import SwiftUI

struct SettingsView: View {
    enum Tab: String, CaseIterable, Identifiable, Hashable {
        case devices, voice, translation, glossary, analysis
        var id: Self { self }

        var title: String {
            switch self {
            case .devices: "Устройства"
            case .voice: "Голос и текст"
            case .translation: "Перевод"
            case .glossary: "Глоссарий"
            case .analysis: "Анализ звонка"
            }
        }

        var systemImage: String {
            switch self {
            case .devices: "hifispeaker.2"
            case .voice: "waveform"
            case .translation: "character.bubble"
            case .glossary: "text.book.closed"
            case .analysis: "doc.text.magnifyingglass"
            }
        }
    }

    @Environment(AppModel.self) private var model
    @State private var selectedTab: Tab

    init(initialTab: Tab = .devices) {
        _selectedTab = State(initialValue: initialTab)
    }

    var body: some View {
        let palette = model.zenPalette
        VStack(spacing: 0) {
            HStack(spacing: 6) {
                ForEach(Tab.allCases) { tab in
                    SettingsTabPill(tab: tab, selected: selectedTab == tab) {
                        selectedTab = tab
                    }
                }
            }
            .frame(maxWidth: .infinity)
            .padding(.horizontal, 16)
            .padding(.vertical, 10)
            .background(palette.headerFill)

            ZenHairline(axis: .horizontal)

            Group {
                switch selectedTab {
                case .devices: DevicesSettings()
                case .voice: VoiceSettings()
                case .translation: TranslationSettings()
                case .glossary: GlossarySettings()
                case .analysis: AnalysisSettingsView()
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .frame(width: 680, height: 590)
        .background(ZenWindowBackground().ignoresSafeArea())
        .background(ZenWindowConfigurator(isDark: palette.isDark))
        .zenTheme(palette)
    }
}

private struct SettingsTabPill: View {
    let tab: SettingsView.Tab
    let selected: Bool
    let action: () -> Void
    @Environment(\.zenPalette) private var palette
    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: 6) {
                Image(systemName: tab.systemImage)
                    .foregroundStyle(selected ? palette.accent : (hovering ? palette.text : palette.desc))
                Text(tab.title)
                    .fontWeight(selected ? .semibold : .regular)
                    .foregroundStyle(selected ? palette.text : (hovering ? palette.text : palette.desc))
                    .lineLimit(1)
                    .fixedSize(horizontal: true, vertical: false)
            }
            .font(.callout)
            .padding(.horizontal, 10)
            .padding(.vertical, 6)
            .background(
                RoundedRectangle(cornerRadius: CGFloat(AppRules.ZEN_RADIUS_CONTROL), style: .continuous)
                    .fill(selected ? palette.accent.opacity(0.16) : (hovering ? palette.paneHot : .clear))
            )
            .overlay(
                RoundedRectangle(cornerRadius: CGFloat(AppRules.ZEN_RADIUS_CONTROL), style: .continuous)
                    .strokeBorder(selected
                                  ? palette.accent.opacity(palette.increaseContrast ? 0.85 : 0.32)
                                  : (palette.increaseContrast ? palette.rim : .clear),
                                  lineWidth: 1)
            )
            .contentShape(RoundedRectangle(cornerRadius: CGFloat(AppRules.ZEN_RADIUS_CONTROL), style: .continuous))
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
    }
}

/// Picker over devices by UID; keeps a stored UID visible even when the device is unplugged.
private struct DevicePicker: View {
    let title: String
    @Binding var uid: String
    let automatic: String
    let devices: [AudioDevice]

    var body: some View {
        Picker(title, selection: $uid) {
            Text(automatic).tag("")
            if !uid.isEmpty, !devices.contains(where: { $0.uid == uid }) {
                Text("Не подключено (\(uid))").tag(uid)
            }
            ForEach(devices) { Text($0.name).tag($0.uid) }
        }
    }
}

private struct DevicesSettings: View {
    @Environment(AppModel.self) private var model
    @Environment(\.zenPalette) private var palette

    var body: some View {
        @Bindable var model = model
        Form {
            Section {
                DevicePicker(title: "Мой микрофон", uid: $model.micUID,
                             automatic: "Автоматически (\(model.autoMicDevice?.name ?? "системный"))",
                             devices: model.inputDevices)
                DevicePicker(title: "Мои наушники", uid: $model.headphonesUID,
                             automatic: "Системный выход (\(model.defaultOutput?.name ?? "—"))",
                             devices: model.headphoneChoices)
                DevicePicker(title: "Вывод в звонок", uid: $model.callOutputUID,
                             automatic: AppRules.callOutputLabel(hasBlackHole: model.blackHoleDevice != nil,
                                                                 hasSetting: !model.callOutputUID.isEmpty) == AppRules.COL_FOUND
                                 ? "BlackHole (найден: \(model.blackHoleDevice?.name ?? ""))"
                                 : "BlackHole (найти автоматически)",
                             devices: model.outputDevices)
            } header: {
                Text("Устройства")
            } footer: {
                Text("Микрофон «Автоматически»: гарнитура (например, AirPods), если звук идёт в неё, иначе микрофон MacBook. "
                     + "В звонилке выберите «BlackHole 2ch» как микрофон, а наушники — как динамик. "
                     + "Изменения применяются при следующем «Старт».")
                    .foregroundStyle(palette.desc)
            }

            if model.speakerWarning {
                Section {
                    Label("Звук идёт в динамики Мака. Микрофон услышит собеседников и начнёт переводить их речь. Наденьте наушники.",
                          systemImage: "exclamationmark.triangle.fill")
                        .foregroundStyle(palette.gold)
                }
            }

            if model.blackHoleState != AppRules.BH_READY {
                let needsReload = model.blackHoleState == AppRules.BH_NEEDS_RELOAD
                Section(needsReload ? "BlackHole установлен — перезапустите звук" : "BlackHole не установлен") {
                    Text(needsReload
                         ? "Драйвер уже на Маке, но звуковая служба macOS его ещё не подхватила. Перезапуск займёт ~1 с."
                         : "Виртуальный микрофон для звонилки. Установите одной кнопкой (Терминал и Homebrew не нужны):")
                    BlackHoleActionButton()
                    Text("Или вручную в Терминале:")
                        .font(.callout)
                        .foregroundStyle(palette.desc)
                    CommandBox(command: needsReload ? BlackHoleCheck.reloadCommand : BlackHoleCheck.installCommand)
                    Button("Проверить снова") { model.refreshCatalogs() }
                        .buttonStyle(ZenGhostButtonStyle())
                }
            }
        }
        .formStyle(.grouped)
        .scrollContentBackground(.hidden)
        .onAppear { model.refreshCatalogs() }
    }
}

private struct VoicePickerRow: View {
    let label: String
    let lang: Lang
    @Binding var selection: String
    let voices: [SpeechVoice]
    @Environment(AppModel.self) private var model
    @Environment(\.zenPalette) private var palette

    var body: some View {
        HStack(spacing: 8) {
            Picker(label, selection: $selection) {
                Text("Автоматически — лучший").tag("")
                if !selection.isEmpty, !voices.contains(where: { $0.id == selection }) {
                    let placeholder = SpeechRules.isNeuralVoice(identifierUTF8: Array(selection.utf8))
                        ? "Нейроголос (загружается…)"
                        : "Выбранный голос (\(selection))"
                    Text(placeholder).tag(selection)
                }
                ForEach(voices, id: \.id) { Text($0.name).tag($0.id) }
            }
            Button {
                Task { await model.previewVoice(lang: lang) }
            } label: {
                Image(systemName: model.previewingLang == lang ? "speaker.wave.2.fill" : "play.circle")
                    .foregroundStyle(model.previewingLang == lang ? palette.accent : palette.desc)
            }
            .buttonStyle(.borderless)
            .disabled(model.previewingLang != nil)
            .accessibilityHint("Прослушать выбранный голос")
        }
    }
}

private struct VoiceSettings: View {
    @Environment(AppModel.self) private var model
    @Environment(\.zenPalette) private var palette
    @State private var ptVoices: [SpeechVoice] = []
    @State private var enVoices: [SpeechVoice] = []
    @State private var ruVoices: [SpeechVoice] = []

    private func reloadVoices() {
        ptVoices = model.availableVoices(for: .ptBR)
        enVoices = model.availableVoices(for: .enUS)
        ruVoices = model.availableVoices(for: .ru)
    }

    var body: some View {
        @Bindable var model = model
        Form {
            Section("Оформление (Zen · T27 OS)") {
                HStack(spacing: 8) {
                    Text("Тема")
                        .foregroundStyle(palette.text)
                    Spacer()
                    HStack(spacing: 6) {
                        ForEach(PonteThemePref.allCases) { pref in
                            ThemeOptionPill(pref: pref, selected: model.themePref == pref) {
                                model.themePref = pref
                            }
                        }
                    }
                }
                Text("Zen Design с палитрами T27 (тёмная) и Paper (светлая).")
                    .font(.callout)
                    .foregroundStyle(palette.desc)
            }
            Section("Нейроголоса Supertonic 3 (Open Source, 44 кГц)") {
                if model.neuralVoicesReady {
                    Label("Активны · 10 голосов (EN, RU, PT-BR)", systemImage: "checkmark.circle.fill")
                        .foregroundStyle(palette.accent)
                } else if model.neuralVoicesDownloading {
                    VStack(alignment: .leading, spacing: 6) {
                        ProgressView(value: model.neuralVoicesProgress)
                        Text("Автозагрузка нейроголосов: \(Int((model.neuralVoicesProgress * 100).rounded())) %… Пока качается, работает системный голос.")
                            .font(.callout)
                            .foregroundStyle(palette.desc)
                    }
                } else {
                    HStack {
                        VStack(alignment: .leading, spacing: 4) {
                            Text(model.neuralVoicesError ?? "Нейроголоса пока не установлены — работает системный голос macOS.")
                                .font(.callout)
                                .foregroundStyle(model.neuralVoicesError == nil ? palette.desc : palette.gold)
                        }
                        Spacer()
                        Button("Скачать нейроголоса (123 МБ)") {
                            Task { await model.downloadNeuralVoices() }
                        }
                        .buttonStyle(ZenGhostButtonStyle())
                        .disabled(!model.neuralRuntimeAvailable)
                    }
                }
            }
            Section("Голоса") {
                VoicePickerRow(label: "Голос pt-BR (в звонок)", lang: .ptBR, selection: $model.voicePT, voices: ptVoices)
                VoicePickerRow(label: "Голос en-US (в звонок)", lang: .enUS, selection: $model.voiceEN, voices: enVoices)
                VoicePickerRow(label: "Голос ru (в наушники)", lang: .ru, selection: $model.voiceRU, voices: ruVoices)
            }
            Section {
                Toggle("Озвучивать русский в наушники", isOn: $model.speakRussian)
            } footer: {
                Text("Выключено по умолчанию: обычно хватает субтитров. Кнопка «Повторить» озвучит фразу и без этого.")
                    .foregroundStyle(palette.desc)
            }
            Section("Размер текста перевода") {
                Slider(value: $model.fontSize,
                       in: Double(AppRules.FONT_MIN_PT)...Double(AppRules.FONT_MAX_PT), step: 1) {
                    Text("\(Int(model.fontSize)) pt")
                        .monospacedDigit()
                }
                Text("Доброе утро! Как у вас дела?")
                    .font(.system(size: model.fontSize, weight: .semibold))
                    .foregroundStyle(palette.text)
            }
        }
        .formStyle(.grouped)
        .scrollContentBackground(.hidden)
        .onAppear { reloadVoices() }
        .onChange(of: model.neuralVoicesReady) { _, _ in reloadVoices() }
    }
}

private struct TranslationSettings: View {
    @Environment(AppModel.self) private var model
    @Environment(\.zenPalette) private var palette

    var body: some View {
        @Bindable var model = model
        let claude = model.claudeAvailable
        let note = AppRules.translatorNote(preferred: model.translatorKind.ruleCode, claudeAvailable: claude)
        Form {
            Section {
                Picker("Переводчик", selection: $model.translatorKind) {
                    Text(TranslatorKind.apple.title).tag(TranslatorKind.apple)
                    Text(TranslatorKind.claude.title).tag(TranslatorKind.claude)
                        .disabled(!claude)
                }
                .pickerStyle(.radioGroup)
                if note != AppRules.TN_NONE {
                    HStack {
                        Text("Claude включится, когда в связке ключей появится элемент «ponte-anthropic-key».")
                            .font(.callout)
                            .foregroundStyle(palette.desc)
                        Spacer()
                        Button("Проверить снова") { model.recheckClaude() }
                            .buttonStyle(ZenGhostButtonStyle())
                    }
                    if note == AppRules.TN_NO_KEY_FALLBACK {
                        Text("Пока ключа нет, используется Apple.")
                            .font(.callout)
                            .foregroundStyle(palette.gold)
                    }
                }
            } header: {
                Text("Перевод")
            } footer: {
                Text("Apple работает на устройстве и бесплатно. Claude учитывает контекст разговора, но нужен интернет и ключ.")
                    .foregroundStyle(palette.desc)
            }

            Section("Мой голос в звонок") {
                Text("Ваша речь уходит в звонок только пока вы держите кнопку или клавишу.")
                    .foregroundStyle(palette.desc)
                Picker("Клавиша push-to-talk", selection: $model.pttKey) {
                    ForEach(PTTKey.allCases) { Text($0.title).tag($0) }
                }
                if model.accessibilityGranted {
                    Label("Клавиша работает поверх любых окон.", systemImage: "checkmark.circle.fill")
                        .foregroundStyle(palette.accent)
                } else {
                    HStack {
                        Label("Сейчас клавиша работает, только когда окно Ponte активно.", systemImage: "info.circle")
                            .foregroundStyle(palette.desc)
                        Spacer()
                        Button("Разрешить…") { model.requestAccessibility() }
                            .buttonStyle(ZenGhostButtonStyle())
                    }
                    Text("Нужно включить Ponte в «Конфиденциальность и безопасность → Универсальный доступ».")
                        .font(.caption)
                        .foregroundStyle(palette.desc)
                }
            }
        }
        .formStyle(.grouped)
        .scrollContentBackground(.hidden)
    }
}

private struct GlossarySettings: View {
    @Environment(AppModel.self) private var model
    @Environment(\.zenPalette) private var palette

    var body: some View {
        @Bindable var model = model
        VStack(alignment: .leading, spacing: 12) {
            Text("Имена и термины в двух формах. Если переводчик оставил слово как есть, Ponte подставит форму из глоссария.")
                .font(.callout)
                .foregroundStyle(palette.desc)
                .fixedSize(horizontal: false, vertical: true)
            HStack {
                Text("Português / English").frame(maxWidth: .infinity, alignment: .leading)
                Text("Русский").frame(maxWidth: .infinity, alignment: .leading)
                Color.clear.frame(width: 24)
            }
            .font(.caption.weight(.semibold))
            .foregroundStyle(palette.desc)
            .padding(.horizontal, 8)
            List {
                ForEach($model.glossary) { $term in
                    HStack(spacing: 8) {
                        TextField("Trinity", text: $term.pt)
                            .textFieldStyle(.roundedBorder)
                        TextField("Тринити", text: $term.ru)
                            .textFieldStyle(.roundedBorder)
                        Button {
                            model.glossary.removeAll { $0.id == term.id }
                        } label: {
                            Image(systemName: "minus.circle.fill").foregroundStyle(palette.desc)
                        }
                        .buttonStyle(.borderless)
                        .accessibilityHint("Удалить")
                    }
                }
            }
            .listStyle(.plain)
            .scrollContentBackground(.hidden)
            .padding(4)
            .background(
                RoundedRectangle(cornerRadius: CGFloat(AppRules.ZEN_RADIUS_CARD), style: .continuous)
                    .fill(palette.paneRest)
            )
            .overlay(
                RoundedRectangle(cornerRadius: CGFloat(AppRules.ZEN_RADIUS_CARD), style: .continuous)
                    .strokeBorder(palette.rim, lineWidth: 1)
            )
            .overlay {
                if model.glossary.isEmpty {
                    Text("Глоссарий пуст").foregroundStyle(palette.muted)
                }
            }
            HStack {
                Button {
                    model.glossary.append(GlossaryTerm(pt: "", ru: ""))
                } label: {
                    Label("Добавить", systemImage: "plus")
                }
                .buttonStyle(ZenActionButtonStyle())
                Spacer()
                Text("Терминов: \(model.glossary.filter(\.isComplete).count)")
                    .foregroundStyle(palette.desc)
            }
        }
        .padding(20)
    }
}

private struct ThemeOptionPill: View {
    let pref: PonteThemePref
    let selected: Bool
    let action: () -> Void
    @Environment(\.zenPalette) private var palette
    @State private var hovering = false

    private var iconName: String {
        switch pref {
        case .dark: "moon.stars.fill"
        case .light: "sun.max.fill"
        case .system: "circle.lefthalf.filled"
        }
    }

    var body: some View {
        Button(action: action) {
            HStack(spacing: 5) {
                Image(systemName: iconName)
                    .foregroundStyle(selected ? palette.accent : (hovering ? palette.text : palette.desc))
                Text(pref.title)
                    .fontWeight(selected ? .semibold : .regular)
                    .foregroundStyle(selected ? palette.text : (hovering ? palette.text : palette.desc))
                    .lineLimit(1)
                    .fixedSize(horizontal: true, vertical: false)
            }
            .font(.callout)
            .padding(.horizontal, 10)
            .padding(.vertical, 5)
            .background(
                RoundedRectangle(cornerRadius: CGFloat(AppRules.ZEN_RADIUS_CONTROL), style: .continuous)
                    .fill(selected ? palette.accent.opacity(0.16) : (hovering ? palette.paneHot : palette.paneRest))
            )
            .overlay(
                RoundedRectangle(cornerRadius: CGFloat(AppRules.ZEN_RADIUS_CONTROL), style: .continuous)
                    .strokeBorder(selected
                                  ? palette.accent.opacity(palette.increaseContrast ? 0.85 : 0.35)
                                  : (palette.increaseContrast ? palette.rim : .clear),
                                  lineWidth: 1)
            )
            .contentShape(RoundedRectangle(cornerRadius: CGFloat(AppRules.ZEN_RADIUS_CONTROL), style: .continuous))
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
    }
}
