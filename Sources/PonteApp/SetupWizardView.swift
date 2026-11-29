import AVFoundation
import PonteAudio
import PonteCore
import PonteSpeech
import SwiftUI
import Translation

extension WizardStep {
    var title: String {
        switch self {
        case .permissions: "Разрешения"
        case .models: "Модели речи"
        case .packs: "Языковые пакеты"
        case .blackHole: "BlackHole"
        case .callApps: "Звонилки"
        case .done: "Готово"
        }
    }

    var systemImage: String {
        switch self {
        case .permissions: "lock.shield"
        case .models: "waveform.badge.magnifyingglass"
        case .packs: "character.book.closed"
        case .blackHole: "cable.connector"
        case .callApps: "phone.bubble"
        case .done: "checkmark.seal"
        }
    }
}

struct PackPair: Hashable {
    let from: Lang
    let to: Lang

    var title: String {
        switch (from, to) {
        case (.ptBR, .ru): "Португальский → русский"
        case (.ru, .ptBR): "Русский → португальский"
        case (.enUS, .ru): "Английский → русский"
        case (.ru, .enUS): "Русский → английский"
        default: "\(from.title) → \(to.title)"
        }
    }

    static let all: [PackPair] = [
        PackPair(from: .ptBR, to: .ru),
        PackPair(from: .ru, to: .ptBR),
        PackPair(from: .enUS, to: .ru),
        PackPair(from: .ru, to: .enUS),
    ]

    static func active(for callLang: Lang) -> [PackPair] {
        [PackPair(from: callLang, to: .ru), PackPair(from: .ru, to: callLang)]
    }
}

/// Wizard-only state: permission and download checks.
@MainActor @Observable
final class SetupState {
    var mic = Permissions.microphone
    var speech = Permissions.speech
    var capture: Check = .unknown
    var captureDetail: String?
    var models: [Lang: Check] = [.ptBR: .unknown, .enUS: .unknown, .ru: .unknown]
    var modelErrors: [Lang: String] = [:]
    var packs: [PackPair: Check] = Dictionary(uniqueKeysWithValues: PackPair.all.map { ($0, .unknown) })
    var packErrors: [PackPair: String] = [:]
    var packConfig: TranslationSession.Configuration?
    var packPair: PackPair?
    var testCall: Check = .unknown
    var testHeadphones: Check = .unknown
    @ObservationIgnored private var pendingBatchPacks: [PackPair] = []
    @ObservationIgnored private var autoPreparedModels = false
    @ObservationIgnored private var autoPromptedPackLanguages: Set<Lang> = []

    func refreshPermissions() {
        mic = Permissions.microphone
        speech = Permissions.speech
    }

    /// Listens to all audio except Ponte for AppRules.CAPTURE_CHECK_MS (macOS asks for the
    /// System Audio Recording permission the first time). The verdict comes from the tap status
    /// and the samples: a tap without the permission delivers only exact zeros.
    func checkCapture() async {
        capture = .busy
        captureDetail = nil
        let source = AppAudioTapSource(target: .systemExceptSelf)
        let meter = CaptureMeter()
        do {
            try source.start { buffer, _ in meter.add(buffer) }
        } catch {
            source.stop()
            capture = .bad
            captureDetail = "Не удалось подключиться к звуку: \(error)"
            return
        }
        try? await Task.sleep(for: .milliseconds(Int(AppRules.CAPTURE_CHECK_MS)))
        let status = AppModel.tapCode(source.status)
        source.stop()
        let (frames, signal) = meter.result
        let light = AppRules.captureCheckLight(tapStatus: status.code, framesSeen: frames > 0, signalSeen: signal)
        capture = Check(light: light)
        switch light {
        case AppRules.LIGHT_OK:
            captureDetail = "Звук других программ слышен."
        case AppRules.LIGHT_WARN:
            captureDetail = "Слышна только тишина. Включите звук в любой программе (видео, музыку) и нажмите «Проверить» ещё раз. "
                + "Если звук играет, а здесь тишина, — разрешите Ponte запись системного звука в Системных настройках."
        default:
            captureDetail = "Звук не приходит" + (status.detail.map { ": \($0)" } ?? ".")
        }
    }

    func prepareModel(_ lang: Lang) async {
        models[lang] = .busy
        modelErrors[lang] = nil
        do {
            try await AppleTranscriber(language: lang).prepare()
            models[lang] = .ok
        } catch {
            models[lang] = .bad
            modelErrors[lang] = error.localizedDescription
        }
    }

    func autoPrepareModelsIfNeeded(speechPerm: PermissionState, callLanguage: Lang, testMode: Bool) async {
        guard !autoPreparedModels, AppRules.autoPreparesSpeech(testMode: testMode, speechPerm: speechPerm.code) else { return }
        autoPreparedModels = true
        let activeLangs = callLanguage == .ru ? [Lang.ru] : [callLanguage, .ru]
        for lang in activeLangs {
            let current = models[lang] ?? .unknown
            if current != .ok && current != .busy {
                await prepareModel(lang)
            }
        }
    }

    func refreshPacks() async {
        let availability = LanguageAvailability()
        for pair in PackPair.all where AppRules.packRefreshable(light: (packs[pair] ?? .unknown).light) {
            let status = await availability.status(from: pair.from.language, to: pair.to.language)
            packs[pair] = Check(light: AppRules.packLight(status: AppleTranslator.availabilityCode(status)))
        }
    }

    /// Triggers the system download sheet through `.translationTask`.
    func downloadPack(_ pair: PackPair) {
        packs[pair] = .busy
        packErrors[pair] = nil
        packPair = pair
        let config = TranslationSession.Configuration(source: pair.from.language,
                                                      target: pair.to.language)
        if packConfig == config {
            packConfig?.invalidate()
        } else {
            packConfig = config
        }
    }

    func downloadPacks(_ pairs: [PackPair]) {
        guard !pairs.isEmpty else { return }
        if packPair != nil {
            for pair in pairs where pair != packPair && !pendingBatchPacks.contains(pair) {
                pendingBatchPacks.append(pair)
            }
            return
        }
        var queue = pairs
        let first = queue.removeFirst()
        pendingBatchPacks = queue
        downloadPack(first)
    }

    func autoDownloadActivePacksIfNeeded(for callLanguage: Lang, translatorChoice: Int32, testMode: Bool) async {
        await refreshPacks()
        let activeMissing = PackPair.active(for: callLanguage).filter {
            AppRules.packDownloadEnabled(light: (packs[$0] ?? .unknown).light)
        }
        let alreadyPrompted = autoPromptedPackLanguages.contains(callLanguage)
        guard packPair == nil,
              AppRules.autoDownloadsPacks(testMode: testMode, wizardShown: false,
                                          translatorChoice: translatorChoice,
                                          missingPacks: Int32(activeMissing.count),
                                          alreadyPrompted: alreadyPrompted) else { return }
        autoPromptedPackLanguages.insert(callLanguage)
        downloadPacks(activeMissing)
    }

    private func advancePackBatch() {
        guard packPair == nil, !pendingBatchPacks.isEmpty else { return }
        let next = pendingBatchPacks.removeFirst()
        downloadPack(next)
    }

    func runPackSession(_ session: TranslationSession) async {
        guard let pair = packPair else { return }
        do {
            try await session.prepareTranslation()
            packs[pair] = .ok
        } catch {
            packs[pair] = .bad
            packErrors[pair] = error.localizedDescription
        }
        packPair = nil
        await refreshPacks()
        if !pendingBatchPacks.isEmpty {
            Task { @MainActor [weak self] in
                self?.advancePackBatch()
            }
        } else {
            packConfig = nil
        }
    }
}

struct SetupWizardView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @State private var state = SetupState()

    var body: some View {
        @Bindable var model = model
        let palette = model.zenPalette
        HStack(spacing: 0) {
            sidebar(palette: palette)
            ZenHairline(axis: .vertical)
            VStack(spacing: 0) {
                ScrollView {
                    VStack(alignment: .leading, spacing: 18) {
                        Label(model.wizardStep.title, systemImage: model.wizardStep.systemImage)
                            .font(.title.weight(.semibold))
                            .foregroundStyle(palette.text)
                        content(for: model.wizardStep)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(28)
                }
                ZenHairline(axis: .horizontal)
                footer
            }
        }
        .frame(width: 840, height: 620)
        .background(ZenWindowBackground().ignoresSafeArea())
        .zenTheme(palette)
        .translationTask(state.packConfig) { session in
            await state.runPackSession(session)
            await model.refreshPackAvailabilityOnly()
        }
        .task {
            model.refreshCatalogs()
            for lang in model.speechModelsReadyLanguages where state.models[lang] != .busy {
                state.models[lang] = .ok
            }
            await state.refreshPacks()
            await model.refreshPackAvailabilityOnly()
        }
    }

    // MARK: Layout

    private func sidebar(palette: ZenPalette) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 10) {
                Image(systemName: "arrow.left.arrow.right.circle.fill")
                    .font(.title)
                    .foregroundStyle(palette.accent)
                VStack(alignment: .leading, spacing: 0) {
                    Text("Ponte").font(.headline).foregroundStyle(palette.text)
                    Text("Первый запуск").font(.caption).foregroundStyle(palette.desc)
                }
            }
            .padding(.bottom, 16)
            ForEach(WizardStep.allCases) { step in
                let active = model.wizardStep == step
                Button {
                    model.wizardStep = step
                } label: {
                    HStack(spacing: 10) {
                        Image(systemName: step.systemImage)
                            .frame(width: 20)
                            .foregroundStyle(active ? palette.accent : palette.desc)
                        Text(step.title)
                            .foregroundStyle(active ? palette.text : palette.desc)
                        Spacer()
                        stepMark(step, palette: palette)
                    }
                    .padding(.horizontal, 10)
                    .padding(.vertical, 7)
                    .background(RoundedRectangle(cornerRadius: CGFloat(AppRules.ZEN_RADIUS_CONTROL), style: .continuous)
                        .fill(active ? palette.accent.opacity(0.16) : .clear))
                    .overlay(RoundedRectangle(cornerRadius: CGFloat(AppRules.ZEN_RADIUS_CONTROL), style: .continuous)
                        .strokeBorder(active && palette.increaseContrast ? palette.rim : .clear, lineWidth: 1))
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
            Spacer()
        }
        .padding(18)
        .frame(width: 230)
        .background(palette.paneRest)
    }

    @ViewBuilder private func stepMark(_ step: WizardStep, palette: ZenPalette) -> some View {
        let activePacks = PackPair.active(for: model.callLanguage)
        let mark = AppRules.wizardStepMark(
            step: step.code,
            micGranted: state.mic.isGranted,
            speechGranted: state.speech.isGranted,
            modelsReady: Int32(state.models.values.filter { $0 == .ok }.count),
            packsReady: Int32(activePacks.filter { state.packs[$0] == .ok }.count),
            blackHoleFound: model.blackHoleDevice != nil,
            testPhraseOK: state.testCall == .ok)
        switch mark {
        case AppRules.MARK_DONE: Image(systemName: "checkmark.circle.fill").foregroundStyle(palette.accent)
        case AppRules.MARK_WARN: Image(systemName: "exclamationmark.circle.fill").foregroundStyle(palette.gold)
        default: EmptyView()
        }
    }

    private var footer: some View {
        HStack {
            Button("Закрыть") { close(finished: false) }
                .buttonStyle(ZenGhostButtonStyle())
                .keyboardShortcut(.cancelAction)
            Spacer()
            if let previous = WizardStep(code: AppRules.wizardPrevious(step: model.wizardStep.code)) {
                Button("Назад") { model.wizardStep = previous }
                    .buttonStyle(ZenGhostButtonStyle())
            }
            if let next = WizardStep(code: AppRules.wizardNext(step: model.wizardStep.code)) {
                Button("Далее") { model.wizardStep = next }
                    .buttonStyle(ZenActionButtonStyle())
                    .keyboardShortcut(.defaultAction)
            } else {
                Button("Начать работу") { close(finished: true) }
                    .buttonStyle(ZenActionButtonStyle())
                    .keyboardShortcut(.defaultAction)
            }
        }
        .padding(.horizontal, 20)
        .padding(.vertical, 14)
    }

    private func close(finished: Bool) {
        model.setupCompleted = AppRules.wizardCompletedAfterClose(wasCompleted: model.setupCompleted, finished: finished)
        dismiss()
    }

    // MARK: Steps

    @ViewBuilder private func content(for step: WizardStep) -> some View {
        switch step {
        case .permissions: permissions
        case .models: models
        case .packs: packs
        case .blackHole: blackHole
        case .callApps: callApps
        case .done: done
        }
    }

    private var permissions: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("macOS спросит каждое разрешение один раз. Если окно не появилось — откройте Системные настройки.")
                .foregroundStyle(model.zenPalette.desc)
            StepRow(icon: "mic", title: "Микрофон", detail: "Слушать вашу русскую речь.",
                    check: check(state.mic)) {
                switch AppRules.permissionAction(state: state.mic.code) {
                case AppRules.PA_OPEN_SETTINGS:
                    Button("Открыть настройки") { Permissions.openPrivacySettings("Privacy_Microphone") }
                case AppRules.PA_REQUEST:
                    Button("Разрешить") { Task { state.mic = await Permissions.requestMicrophone() } }
                default:
                    EmptyView()
                }
            }
            StepRow(icon: "speaker.wave.2", title: "Запись звука программ",
                    detail: state.captureDetail ?? "Слышать собеседников из Zoom, браузера, Telegram и других программ.",
                    check: state.capture) {
                Button("Проверить") { Task { await state.checkCapture() } }
                    .disabled(state.capture == .busy)
                if AppRules.captureNeedsSettings(light: state.capture.light) {
                    Button("Открыть настройки") { Permissions.openPrivacySettings("Privacy_ScreenCapture") }
                }
            }
            StepRow(icon: "waveform", title: "Распознавание речи", detail: "Превращать речь в текст на этом Маке.",
                    check: check(state.speech)) {
                switch AppRules.permissionAction(state: state.speech.code) {
                case AppRules.PA_OPEN_SETTINGS:
                    Button("Открыть настройки") { Permissions.openPrivacySettings("Privacy_SpeechRecognition") }
                case AppRules.PA_REQUEST:
                    Button("Разрешить") { Task { state.speech = await Permissions.requestSpeech() } }
                default:
                    EmptyView()
                }
            }
            StepRow(icon: "keyboard", title: "Универсальный доступ (необязательно)",
                    detail: "Чтобы клавиша push-to-talk работала, когда активно окно звонка.",
                    check: Check(light: AppRules.accessibilityLight(granted: model.accessibilityGranted))) {
                if !model.accessibilityGranted {
                    HStack(spacing: 8) {
                        Button("Разрешить…") { model.requestAccessibility() }
                        Button("Открыть настройки") { Permissions.openPrivacySettings("Privacy_Accessibility") }
                    }
                }
            }
        }
        .onAppear { state.refreshPermissions() }
    }

    private var models: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Распознавание работает на устройстве. Модели скачиваются один раз; если они уже есть, проверка займёт секунду.")
                .foregroundStyle(model.zenPalette.desc)
            StepRow(icon: "text.bubble", title: "Português (Brasil)", detail: state.modelErrors[.ptBR] ?? "Речь собеседников (PT-BR).",
                    check: state.models[.ptBR] ?? .unknown) {
                Button("Скачать") { Task { await state.prepareModel(.ptBR) } }
                    .disabled(state.models[.ptBR] == .busy)
            }
            StepRow(icon: "text.bubble", title: "English (US)", detail: state.modelErrors[.enUS] ?? "Речь собеседников (EN).",
                    check: state.models[.enUS] ?? .unknown) {
                Button("Скачать") { Task { await state.prepareModel(.enUS) } }
                    .disabled(state.models[.enUS] == .busy)
            }
            StepRow(icon: "text.bubble", title: "Русский", detail: state.modelErrors[.ru] ?? "Ваша речь.",
                    check: state.models[.ru] ?? .unknown) {
                Button("Скачать") { Task { await state.prepareModel(.ru) } }
                    .disabled(state.models[.ru] == .busy)
            }
            Button {
                Task {
                    async let pt: Void = state.prepareModel(.ptBR)
                    async let en: Void = state.prepareModel(.enUS)
                    async let ru: Void = state.prepareModel(.ru)
                    _ = await (pt, en, ru)
                }
            } label: {
                Label("Скачать все модели", systemImage: "arrow.down.circle")
            }
            .buttonStyle(ZenActionButtonStyle())
            ZenHairline(axis: .horizontal)
            HStack(spacing: 12) {
                Image(systemName: "waveform.and.mic")
                    .font(.title3)
                    .frame(width: 28)
                    .foregroundStyle(model.zenPalette.desc)
                VStack(alignment: .leading, spacing: 2) {
                    Text("Нейроголоса Supertonic 3 (EN, RU, PT-BR · 44 кГц)")
                        .font(.callout.weight(.medium))
                    if model.neuralVoicesReady {
                        Text("Установлены — естественная озвучка в звонке и наушниках.")
                            .font(.caption)
                            .foregroundStyle(model.zenPalette.accent)
                    } else if model.neuralVoicesDownloading {
                        ProgressView(value: model.neuralVoicesProgress)
                        Text("Загрузка в фоне: \(Int((model.neuralVoicesProgress * 100).rounded())) % (пока используется системный голос).")
                            .font(.caption)
                            .foregroundStyle(model.zenPalette.desc)
                    } else {
                        Text(model.neuralVoicesError ?? "Скачиваются автоматически (~123 МБ) и улучшают качество озвучки.")
                            .font(.caption)
                            .foregroundStyle(model.neuralVoicesError == nil ? model.zenPalette.desc : model.zenPalette.gold)
                    }
                }
                Spacer()
                if !model.neuralVoicesReady && !model.neuralVoicesDownloading && model.neuralRuntimeAvailable {
                    Button("Скачать") { Task { await model.downloadNeuralVoices() } }
                        .buttonStyle(ZenGhostButtonStyle())
                }
            }
        }
        .onAppear {
            state.refreshPermissions()
            Task {
                await state.autoPrepareModelsIfNeeded(speechPerm: state.speech,
                                                      callLanguage: model.callLanguage,
                                                      testMode: model.launch.isTestMode)
            }
        }
        .onChange(of: state.models) { _, updated in
            for (lang, check) in updated where check == .ok {
                model.markSpeechModelReady(lang)
            }
        }
    }

    private var packs: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Перевод Apple работает без интернета. macOS покажет окно скачивания языков — подтвердите его.")
                .foregroundStyle(model.zenPalette.desc)
            ForEach(PackPair.all, id: \.self) { pair in
                StepRow(icon: "character.bubble",
                        title: pair.title,
                        detail: state.packErrors[pair] ?? (state.packs[pair] == .ok ? "Установлен." : "Нужно скачать."),
                        check: state.packs[pair] ?? .unknown) {
                    Button("Скачать") { state.downloadPack(pair) }
                        .disabled(!AppRules.packDownloadEnabled(light: (state.packs[pair] ?? .unknown).light))
                }
            }
            let missingPairs = PackPair.all.filter {
                AppRules.packDownloadEnabled(light: (state.packs[$0] ?? .unknown).light)
            }
            HStack(spacing: 10) {
                if !missingPairs.isEmpty {
                    Button {
                        let activeMissing = PackPair.active(for: model.callLanguage).filter {
                            AppRules.packDownloadEnabled(light: (state.packs[$0] ?? .unknown).light)
                        }
                        state.downloadPacks(activeMissing.isEmpty ? missingPairs : activeMissing)
                    } label: {
                        Label("Скачать недостающие пакеты", systemImage: "arrow.down.circle")
                    }
                    .buttonStyle(ZenActionButtonStyle())
                    .disabled(state.packPair != nil)
                }
                Button("Проверить снова") {
                    Task {
                        await state.refreshPacks()
                        await model.refreshPackAvailabilityOnly()
                    }
                }
                .buttonStyle(ZenGhostButtonStyle())
            }
        }
        .onAppear {
            Task {
                await state.autoDownloadActivePacksIfNeeded(for: model.callLanguage,
                                                            translatorChoice: model.effectiveTranslatorChoice,
                                                            testMode: model.launch.isTestMode)
            }
        }
    }

    private var blackHole: some View {
        let palette = model.zenPalette
        return VStack(alignment: .leading, spacing: 14) {
            Text("BlackHole — бесплатный виртуальный микрофон. Ponte отправляет в него перевод вашей речи, а звонилка берёт его как микрофон.")
                .fixedSize(horizontal: false, vertical: true)
            switch model.blackHoleState {
            case AppRules.BH_READY:
                Label("Найден: \(model.blackHoleDevice?.name ?? "BlackHole")", systemImage: "checkmark.circle.fill")
                    .foregroundStyle(palette.accent)
                    .font(.headline)
            case AppRules.BH_NEEDS_RELOAD:
                Label("Установлен — нужно перезапустить звук macOS", systemImage: "exclamationmark.triangle.fill")
                    .foregroundStyle(palette.gold)
                    .font(.headline)
                Text("macOS загружает новые аудиодрайверы только при запуске звуковой службы — ожидание минуты не поможет. Перезапуск займёт ~1 с (звук на мгновение прервётся).")
                    .font(.callout)
                    .foregroundStyle(palette.desc)
                    .fixedSize(horizontal: false, vertical: true)
                BlackHoleActionButton()
                Text("Или вручную в Терминале:")
                    .font(.callout)
                    .foregroundStyle(palette.desc)
                CommandBox(command: BlackHoleCheck.reloadCommand)
                Text("Либо перезагрузите Мак.")
                    .font(.callout)
                    .foregroundStyle(palette.desc)
            default:
                Label("Не установлен", systemImage: "xmark.circle.fill")
                    .foregroundStyle(palette.danger)
                    .font(.headline)
                BlackHoleActionButton()
                Text("Скачает официальный подписанный драйвер BlackHole 2ch и запросит пароль администратора macOS — Терминал и Homebrew не нужны.")
                    .font(.callout)
                    .foregroundStyle(palette.desc)
                    .fixedSize(horizontal: false, vertical: true)
                Text("Или вручную в Терминале (через Homebrew):")
                    .font(.callout)
                    .foregroundStyle(palette.desc)
                CommandBox(command: BlackHoleCheck.installCommand)
                Text("Нужен Homebrew (brew.sh). Команда установит BlackHole и сразу перезапустит звуковую службу macOS без перезагрузки Мака.")
                    .font(.callout)
                    .foregroundStyle(palette.desc)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Button("Проверить снова") { model.refreshCatalogs() }
                .buttonStyle(ZenGhostButtonStyle())
        }
    }

    private var callApps: some View {
        let palette = model.zenPalette
        return VStack(alignment: .leading, spacing: 14) {
            Text("В каждой звонилке один раз выберите **Микрофон — BlackHole 2ch**, **Динамик — ваши наушники**. Тогда собеседники слышат перевод, а вы — их.")
                .fixedSize(horizontal: false, vertical: true)
            if model.speakerWarning {
                Label("Сейчас звук идёт в динамики Мака (\(model.listeningDevice?.name ?? "")). Микрофон услышит собеседников — наденьте наушники.",
                      systemImage: "exclamationmark.triangle.fill")
                    .foregroundStyle(palette.gold)
                    .fixedSize(horizontal: false, vertical: true)
            }
            VStack(alignment: .leading, spacing: 10) {
                AppInstruction(name: "Google Meet в BrowserOS", bundleID: "com.browseros.BrowserClaw",
                               text: "В звонке Meet: ⋮ → Настройки → Аудио: Микрофон — «BlackHole 2ch», Динамики — ваши наушники. "
                                   + "В Ponte выберите источник «BrowserOS (Meet)». BrowserOS нужен доступ к микрофону в macOS "
                                   + "(Системные настройки → Конфиденциальность и безопасность → Микрофон), иначе Meet не увидит BlackHole. "
                                   + "Meet в Chrome или другом браузере на Chromium настраивается так же.")
                AppInstruction(name: "Zoom", bundleID: "us.zoom.xos",
                               text: "Настройки → Звук: Динамик — наушники, Микрофон — BlackHole 2ch. Снимите «Автоматически регулировать громкость микрофона».")
                AppInstruction(name: "Google Meet", bundleID: "com.google.Chrome",
                               text: "В звонке: ⋮ → Настройки → Аудио: Микрофон — BlackHole 2ch, Динамики — наушники. В Ponte выберите источник Chrome или Safari.")
                AppInstruction(name: "Telegram", bundleID: "ru.keepcoder.Telegram",
                               text: "Настройки → «Динамики и камера» (или шестерёнка в окне звонка): Микрофон — BlackHole 2ch, Динамики — наушники.")
                AppInstruction(name: "WhatsApp", bundleID: "net.whatsapp.WhatsApp",
                               text: "Настройки → Звонки (или меню устройств в окне звонка): Микрофон — BlackHole 2ch, Динамик — наушники.")
                AppInstruction(name: "FaceTime, Teams", bundleID: "com.apple.FaceTime",
                               text: "FaceTime: меню «Видео» → Микрофон — BlackHole 2ch. Teams: Настройки → Устройства.")
            }
            ZenHairline(axis: .horizontal)
            Text("Проверка: скажите тестовую фразу в BlackHole. Попросите собеседника или сделайте тестовый звонок в Zoom (Настройки → Звук → «Проверить микрофон»).")
                .font(.callout)
                .foregroundStyle(palette.desc)
                .fixedSize(horizontal: false, vertical: true)
            if model.blackHoleDevice == nil {
                Label("Сначала установите BlackHole (предыдущий шаг).", systemImage: "exclamationmark.triangle.fill")
                    .font(.callout)
                    .foregroundStyle(palette.gold)
            }
            HStack(spacing: 12) {
                Button {
                    Task {
                        state.testCall = .busy
                        do {
                            try await model.playTestPhrase(intoCall: true)
                            state.testCall = .ok
                        } catch {
                            state.testCall = .bad
                        }
                    }
                } label: {
                    Label("Тестовая фраза в BlackHole", systemImage: "play.circle.fill")
                }
                .buttonStyle(ZenActionButtonStyle())
                .disabled(!model.enabled(AppRules.BTN_TEST_CALL, busy: state.testCall == .busy))
                Button {
                    Task {
                        state.testHeadphones = .busy
                        do {
                            try await model.playTestPhrase(intoCall: false)
                            state.testHeadphones = .ok
                        } catch {
                            state.testHeadphones = .bad
                        }
                    }
                } label: {
                    Label("Прослушать в наушниках", systemImage: "headphones")
                }
                .buttonStyle(ZenGhostButtonStyle())
                .disabled(!model.enabled(AppRules.BTN_TEST_HEADPHONES, busy: state.testHeadphones == .busy))
                if state.testCall == .busy || state.testHeadphones == .busy {
                    ProgressView().controlSize(.small)
                }
            }
            Text("«\(model.currentTestPhrase)»")
                .font(.callout)
                .italic()
                .foregroundStyle(palette.desc)
        }
    }

    private var done: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Как пользоваться:")
                .font(.headline)
            VStack(alignment: .leading, spacing: 8) {
                Label("Сверху выберите программу звонка (или «Весь звук Мака») и нажмите «Старт».", systemImage: "1.circle")
                Label("Слева — перевод собеседников. Справа — ваш перевод, который слышат они.", systemImage: "2.circle")
                Label("«Пауза голоса в звонок» — сказать что-то без перевода. «Сказать заново» — повторить фразу.", systemImage: "3.circle")
                Label("Кнопка субтитров на панели показывает перевод поверх окна звонка.", systemImage: "4.circle")
                Label("После «Стоп» стенограмма сохраняется в ~/Documents/Ponte.", systemImage: "5.circle")
            }
            .fixedSize(horizontal: false, vertical: true)
            Text("Мастер всегда можно открыть снова кнопкой с волшебной палочкой.")
                .foregroundStyle(model.zenPalette.desc)
        }
    }

    private func check(_ permission: PermissionState) -> Check {
        Check(light: AppRules.permissionLight(state: permission.code))
    }
}

/// Counts what the capture check heard (called on the tap's delivery queue).
private final class CaptureMeter: @unchecked Sendable {
    private let lock = NSLock()
    private var frames = 0
    private var signal = false

    func add(_ buffer: AVAudioPCMBuffer) {
        let (rms, peak) = buffer.laneLevels
        let heard = AudioRules.hasSignal(peak: peak, rms: rms)
        lock.withLock {
            frames += Int(buffer.frameLength)
            signal = signal || heard
        }
    }

    var result: (frames: Int, signal: Bool) { lock.withLock { (frames, signal) } }
}

private struct StepRow<Actions: View>: View {
    let icon: String
    let title: String
    let detail: String
    let check: Check
    @ViewBuilder var actions: Actions
    @Environment(\.zenPalette) private var palette

    var body: some View {
        HStack(alignment: .center, spacing: 14) {
            Image(systemName: icon)
                .font(.title3)
                .frame(width: 28)
                .foregroundStyle(palette.accent)
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.headline).foregroundStyle(palette.text)
                Text(detail)
                    .font(.callout)
                    .foregroundStyle(palette.desc)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 12)
            actions
                .buttonStyle(ZenGhostButtonStyle())
            Group {
                switch check {
                case .ok: Image(systemName: "checkmark.circle.fill").foregroundStyle(palette.accent)
                case .bad: Image(systemName: "xmark.circle.fill").foregroundStyle(palette.danger)
                case .busy: ProgressView().controlSize(.small)
                case .warn: Image(systemName: "exclamationmark.circle.fill").foregroundStyle(palette.gold)
                case .unknown: Image(systemName: "circle").foregroundStyle(palette.muted)
                }
            }
            .font(.title3)
            .frame(width: 24)
        }
        .padding(12)
        .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(palette.paneRest))
        .overlay(
            RoundedRectangle(cornerRadius: 10, style: .continuous)
                .strokeBorder(palette.increaseContrast ? palette.rim : Color.clear, lineWidth: 1)
        )
    }
}

private struct AppInstruction: View {
    let name: String
    let bundleID: String
    let text: String

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Group {
                if let icon = AppIcons.icon(for: bundleID) {
                    Image(nsImage: icon)
                } else {
                    Image(systemName: "phone.circle")
                }
            }
            .frame(width: 18)
            Text("**\(name).** \(text)")
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}
