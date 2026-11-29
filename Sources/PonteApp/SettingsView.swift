import PonteAudio
import PonteCore
import PonteSpeech
import SwiftUI

struct SettingsView: View {
    var body: some View {
        TabView {
            DevicesSettings()
                .tabItem { Label("Устройства", systemImage: "hifispeaker.2") }
            VoiceSettings()
                .tabItem { Label("Голос и текст", systemImage: "waveform") }
            TranslationSettings()
                .tabItem { Label("Перевод", systemImage: "character.bubble") }
            GlossarySettings()
                .tabItem { Label("Глоссарий", systemImage: "text.book.closed") }
            AnalysisSettingsView()
                .tabItem { Label("Анализ звонка", systemImage: "doc.text.magnifyingglass") }
        }
        .frame(width: 600, height: 470)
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
                    .foregroundStyle(.secondary)
            }

            if model.speakerWarning {
                Section {
                    Label("Звук идёт в динамики Мака. Микрофон услышит собеседников и начнёт переводить их речь. Наденьте наушники.",
                          systemImage: "exclamationmark.triangle.fill")
                        .foregroundStyle(.orange)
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
                        .foregroundStyle(.secondary)
                    CommandBox(command: needsReload ? BlackHoleCheck.reloadCommand : BlackHoleCheck.installCommand)
                    Button("Проверить снова") { model.refreshCatalogs() }
                }
            }
        }
        .formStyle(.grouped)
        .onAppear { model.refreshCatalogs() }
    }
}

private struct VoicePickerRow: View {
    let label: String
    let lang: Lang
    @Binding var selection: String
    let voices: [SpeechVoice]
    @Environment(AppModel.self) private var model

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
                    .foregroundStyle(model.previewingLang == lang ? Color.accentColor : Color.secondary)
            }
            .buttonStyle(.borderless)
            .disabled(model.previewingLang != nil)
            .accessibilityHint("Прослушать выбранный голос")
        }
    }
}

private struct VoiceSettings: View {
    @Environment(AppModel.self) private var model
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
            Section("Нейроголоса Supertonic 3 (Open Source, 44 кГц)") {
                if model.neuralVoicesReady {
                    Label("Активны · 10 голосов (EN, RU, PT-BR)", systemImage: "checkmark.circle.fill")
                        .foregroundStyle(.green)
                } else if model.neuralVoicesDownloading {
                    VStack(alignment: .leading, spacing: 6) {
                        ProgressView(value: model.neuralVoicesProgress)
                        Text("Автозагрузка нейроголосов: \(Int((model.neuralVoicesProgress * 100).rounded())) %… Пока качается, работает системный голос.")
                            .font(.callout)
                            .foregroundStyle(.secondary)
                    }
                } else {
                    HStack {
                        VStack(alignment: .leading, spacing: 4) {
                            Text(model.neuralVoicesError ?? "Нейроголоса пока не установлены — работает системный голос macOS.")
                                .font(.callout)
                                .foregroundStyle(model.neuralVoicesError == nil ? AnyShapeStyle(.secondary) : AnyShapeStyle(.orange))
                        }
                        Spacer()
                        Button("Скачать нейроголоса (123 МБ)") {
                            Task { await model.downloadNeuralVoices() }
                        }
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
                    .foregroundStyle(.secondary)
            }
            Section("Размер текста перевода") {
                Slider(value: $model.fontSize,
                       in: Double(AppRules.FONT_MIN_PT)...Double(AppRules.FONT_MAX_PT), step: 1) {
                    Text("\(Int(model.fontSize)) pt")
                        .monospacedDigit()
                }
                Text("Доброе утро! Как у вас дела?")
                    .font(.system(size: model.fontSize, weight: .semibold))
            }
        }
        .formStyle(.grouped)
        .onAppear { reloadVoices() }
        .onChange(of: model.neuralVoicesReady) { _, _ in reloadVoices() }
    }
}

private struct TranslationSettings: View {
    @Environment(AppModel.self) private var model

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
                            .foregroundStyle(.secondary)
                        Spacer()
                        Button("Проверить снова") { model.recheckClaude() }
                    }
                    if note == AppRules.TN_NO_KEY_FALLBACK {
                        Text("Пока ключа нет, используется Apple.")
                            .font(.callout)
                            .foregroundStyle(.orange)
                    }
                }
            } header: {
                Text("Перевод")
            } footer: {
                Text("Apple работает на устройстве и бесплатно. Claude учитывает контекст разговора, но нужен интернет и ключ.")
                    .foregroundStyle(.secondary)
            }

            Section("Мой голос в звонок") {
                Text("Ваша речь уходит в звонок только пока вы держите кнопку или клавишу.")
                    .foregroundStyle(.secondary)
                Picker("Клавиша push-to-talk", selection: $model.pttKey) {
                    ForEach(PTTKey.allCases) { Text($0.title).tag($0) }
                }
                if model.accessibilityGranted {
                    Label("Клавиша работает поверх любых окон.", systemImage: "checkmark.circle.fill")
                        .foregroundStyle(.green)
                } else {
                    HStack {
                        Label("Сейчас клавиша работает, только когда окно Ponte активно.", systemImage: "info.circle")
                            .foregroundStyle(.secondary)
                        Spacer()
                        Button("Разрешить…") { model.requestAccessibility() }
                    }
                    Text("Нужно включить Ponte в «Конфиденциальность и безопасность → Универсальный доступ».")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
        }
        .formStyle(.grouped)
    }
}

private struct GlossarySettings: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        @Bindable var model = model
        VStack(alignment: .leading, spacing: 12) {
            Text("Имена и термины в двух формах. Если переводчик оставил слово как есть, Ponte подставит форму из глоссария.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            HStack {
                Text("Português / English").frame(maxWidth: .infinity, alignment: .leading)
                Text("Русский").frame(maxWidth: .infinity, alignment: .leading)
                Color.clear.frame(width: 24)
            }
            .font(.caption.weight(.semibold))
            .foregroundStyle(.secondary)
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
                            Image(systemName: "minus.circle.fill").foregroundStyle(.secondary)
                        }
                        .buttonStyle(.borderless)
                        .accessibilityHint("Удалить")
                    }
                }
            }
            .listStyle(.bordered(alternatesRowBackgrounds: true))
            .overlay {
                if model.glossary.isEmpty {
                    Text("Глоссарий пуст").foregroundStyle(.tertiary)
                }
            }
            HStack {
                Button {
                    model.glossary.append(GlossaryTerm(pt: "", ru: ""))
                } label: {
                    Label("Добавить", systemImage: "plus")
                }
                Spacer()
                Text("Терминов: \(model.glossary.filter(\.isComplete).count)")
                    .foregroundStyle(.secondary)
            }
        }
        .padding(20)
    }
}
