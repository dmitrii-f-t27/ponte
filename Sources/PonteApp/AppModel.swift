import AppKit
import AVFoundation
import Foundation
import Observation
import os
import PonteAudio
import PonteCamera
import PonteCore
import PontePeer
import PonteSpeech
import SwiftUI
import Translation

/// A status light (AppRules.LIGHT_*), as the views draw it.
enum Check: Equatable {
    case unknown, ok, bad, busy, warn

    var light: Int32 {
        switch self {
        case .unknown: AppRules.LIGHT_UNKNOWN
        case .ok: AppRules.LIGHT_OK
        case .bad: AppRules.LIGHT_BAD
        case .busy: AppRules.LIGHT_BUSY
        case .warn: AppRules.LIGHT_WARN
        }
    }

    init(light: Int32) {
        switch light {
        case AppRules.LIGHT_OK: self = .ok
        case AppRules.LIGHT_BAD: self = .bad
        case AppRules.LIGHT_BUSY: self = .busy
        case AppRules.LIGHT_WARN: self = .warn
        default: self = .unknown
        }
    }
}

enum RunState: Equatable {
    case idle, starting, running, stopping

    var code: Int32 {
        switch self {
        case .idle: AppRules.RUN_IDLE
        case .starting: AppRules.RUN_STARTING
        case .running: AppRules.RUN_RUNNING
        case .stopping: AppRules.RUN_STOPPING
        }
    }

    init(code: Int32) {
        switch code {
        case AppRules.RUN_STARTING: self = .starting
        case AppRules.RUN_RUNNING: self = .running
        case AppRules.RUN_STOPPING: self = .stopping
        default: self = .idle
        }
    }
}

/// Raw values are the AppRules.WZ_* codes.
enum WizardStep: Int, CaseIterable, Identifiable {
    case permissions, models, packs, blackHole, callApps, done
    var id: Int { rawValue }
    var code: Int32 { Int32(rawValue) }
    init?(code: Int32) { self.init(rawValue: Int(code)) }
}

struct Banner: Identifiable, Equatable {
    enum Kind {
        case error, warning, info

        /// AppRules.BK_* (BK_NONE never makes a banner; it reads as info).
        init(code: Int32) {
            switch code {
            case AppRules.BK_ERROR: self = .error
            case AppRules.BK_WARNING: self = .warning
            default: self = .info
            }
        }
    }
    enum Action: Equatable {
        case openWizard(WizardStep)
        case reveal(URL)
        case accessibility
        /// System Settings → Privacy & Security pane (anchor such as "Privacy_ScreenCapture").
        case privacySettings(String)
        /// The checklist «Перед звонком».
        case openChecklist
        /// Download missing Apple Translation language packs for the active call language.
        case downloadPacks
    }

    let id = UUID()
    let kind: Kind
    let text: String
    var action: Action?
    var actionTitle: String?
}

/// The silence warning of one call. AppRules.silenceBanner decides from the source light: give the warning
/// once while the light is WARN, take it down as soon as the light is anything else. This keeps only what
/// the rule needs: whether the warning was given, and which banner on screen is the warning.
struct SilenceWarning {
    private(set) var warned = false
    private var bannerID: UUID?

    /// A new call.
    mutating func reset() {
        warned = false
        bannerID = nil
    }

    /// The banner to show after a poll that read `sourceLight` (AppRules.LIGHT_*); `current` is the banner on screen.
    mutating func banner(after current: Banner?, sourceLight: Int32, sourceName: String?) -> Banner? {
        let silenceShown = bannerID.map { current?.id == $0 } ?? false
        switch AppRules.silenceBanner(sourceLight: sourceLight, alreadyWarned: warned,
                                      errorShown: current?.kind == .error, silenceShown: silenceShown) {
        case AppRules.SB_MARK:
            warned = true
            return current
        case AppRules.SB_SHOW:
            warned = true
            let warning = Banner(kind: .warning, text: AppModel.silenceText(sourceName),
                                 action: .privacySettings("Privacy_ScreenCapture"), actionTitle: "Открыть настройки")
            bannerID = warning.id
            return warning
        case AppRules.SB_CLEAR:
            bannerID = nil
            return nil
        default:
            return current
        }
    }
}

/// The call's red banner when the call app does not listen to BlackHole, or listens to a real microphone
/// (AppRules.listenerBanner: the checklist's listener row is red during a call). This keeps only what the rule
/// needs: since when the row is red, which banner on screen is this one, and whether the owner closed it.
struct ListenerWarning {
    private var bannerID: UUID?
    private var dismissed = false
    private var badSince: Date?

    /// A new call.
    mutating func reset() {
        bannerID = nil
        dismissed = false
        badSince = nil
    }

    /// The banner to show after a poll; `mark` is the listener row's AppRules.CK_*, `text` its red text.
    mutating func banner(after current: Banner?, runState: Int32, mark: Int32, now: Date, text: () -> String) -> Banner? {
        // Gone from the screen: closed by the owner (nothing took its place) or replaced by another banner.
        let gone = bannerID != nil && current?.id != bannerID
        if gone { bannerID = nil }
        let streak = AppRules.listenerStreak(mark: mark)
        dismissed = AppRules.listenerDismissed(dismissed: dismissed, gone: gone, closed: current == nil, streak: streak)
        if streak {
            if badSince == nil { badSince = now }
        } else {
            badSince = nil
        }
        let msBad = badSince.map { millis(now.timeIntervalSince($0)) } ?? -1
        let otherErrorShown = current?.kind == .error && bannerID == nil
        switch AppRules.listenerBannerGuarded(runState: runState, mark: mark, msBad: msBad,
                                              shown: bannerID != nil, dismissed: dismissed,
                                              otherErrorShown: otherErrorShown) {
        case AppRules.LB_SHOW:
            let wanted = text()
            if bannerID != nil, current?.text == wanted { return current }
            let warning = Banner(kind: .error, text: wanted, action: .openChecklist, actionTitle: "Перед звонком")
            bannerID = warning.id
            return warning
        case AppRules.LB_CLEAR:
            bannerID = nil
            return nil
        default:
            return current
        }
    }
}

/// Which sheet the main window shows (one at a time).
enum MainSheet: Identifiable {
    case wizard, checklist
    var id: Self { self }
}

/// The app state: settings, both lanes, status row, transcript. Decisions come from AppRules.
@MainActor @Observable
final class AppModel {
    @ObservationIgnored private let defaults = UserDefaults.standard
    /// Launch arguments (test mode, autostart, wizard step). Never persisted.
    @ObservationIgnored let launch: LaunchOptions
    @ObservationIgnored private let log = Logger(subsystem: "app.ponte.translator", category: "app")
    @ObservationIgnored let deviceCatalog = CoreAudioDeviceCatalog()
    @ObservationIgnored let appCatalog = RunningAudioAppCatalog()
    @ObservationIgnored private let memory = ConversationMemory()
    @ObservationIgnored private let echoGuard = EchoGuard()
    /// The outgoing lane hears a live microphone (not a test file): the echo guard applies only then.
    @ObservationIgnored private var echoMicIsLive = true
    @ObservationIgnored private var incomingLane: TranslationLane?
    @ObservationIgnored private var outgoingLane: TranslationLane?
    @ObservationIgnored private let ptt = PushToTalkMonitor()
    @ObservationIgnored private var pollTask: Task<Void, Never>?
    @ObservationIgnored private var overlay: SubtitleOverlayController?
    @ObservationIgnored private var claudeChecked = false
    @ObservationIgnored private var cachedClaude: ClaudeTranslator?
    @ObservationIgnored private var activationObserver: NSObjectProtocol?
    @ObservationIgnored private var accessibilityObserver: NSObjectProtocol?
    @ObservationIgnored private var appearanceObserver: NSObjectProtocol?
    @ObservationIgnored private var incomingTap: AppAudioTapSource?
    @ObservationIgnored private var outgoingMic: MicSource?
    @ObservationIgnored private var terminationSignal: DispatchSourceSignal?
    @ObservationIgnored private var silenceWarning = SilenceWarning()
    @ObservationIgnored private var listenerWarning = ListenerWarning()
    @ObservationIgnored private var launched = false
    @ObservationIgnored private var pendingAutoPacks: [PackPair] = []
    @ObservationIgnored private var promptedPackLanguages: Set<Lang> = []
    @ObservationIgnored private var modelPrepGeneration = 0
    /// The call analysis (CallAnalysisModel.swift): notes during a call, the report after it.
    let analysis = CallAnalysisModel()
    /// «Камера в Meet»: started by the app when the window appears (never in tests).
    let camera = CameraModel()

    // MARK: Catalog snapshots

    var devices: [AudioDevice] = []
    var audioApps: [AudioApp] = []
    var defaultOutput: AudioDevice?
    var blackHoleDevice: AudioDevice?
    var blackHoleDriverOnDisk = false
    var reloadingCoreAudio = false
    var reloadCoreAudioError: String?
    var accessibilityGranted = PushToTalkMonitor.hasGlobalPermission
    /// The owner listens on a loudspeaker (built-in or display speakers, AirPlay):
    /// AudioRules.echoRisk of the listening device is echoSpeaker. Shows «наденьте наушники».
    var speakerWarning = false
    /// The listening output is headphones or a headset (AudioRules.isHeadphonesLike).
    var headphonesLike = false
    /// Ponte's microphone when the settings say «Автоматически» (AudioRules.pickAutoMicIndex).
    var autoMicDevice: AudioDevice?
    /// Who listens to BlackHole (AudioInputReaders.check), re-read while the checklist is open or a call runs.
    var listener = ListenerCheck.unknown

    // MARK: Settings (persisted)

    var sourceKey: String { didSet { defaults.set(sourceKey, forKey: PrefKey.source) } }
    var micUID: String { didSet { defaults.set(micUID, forKey: PrefKey.micUID) } }
    var headphonesUID: String {
        didSet {
            defaults.set(headphonesUID, forKey: PrefKey.headphonesUID)
            refreshSpeakerWarning()
            if peerOn { peerVoices.setDevice(headphonesDevice) }
        }
    }
    var callOutputUID: String {
        didSet {
            defaults.set(callOutputUID, forKey: PrefKey.callOutputUID)
            refreshCatalogs()
        }
    }
    var callLanguage: Lang {
        didSet {
            let validated = Lang(specCode: AppRules.validCallLang(callLanguage.specCode))
            if validated != callLanguage {
                callLanguage = validated
                return
            }
            defaults.set(callLanguage.rawValue, forKey: PrefKey.callLanguage)
            updateClaudeGlossary()
            if launched && !launch.isTestMode {
                Task { await checkAndPrepareDefaultModels() }
            }
        }
    }
    var voicePT: String {
        didSet {
            defaults.set(voicePT, forKey: PrefKey.voicePT)
            liveSynth?.voiceIdentifiers = voiceMap   // the next phrase already speaks with the new voice
        }
    }
    var voiceEN: String {
        didSet {
            defaults.set(voiceEN, forKey: PrefKey.voiceEN)
            liveSynth?.voiceIdentifiers = voiceMap
        }
    }
    /// When the owner held the talk key (the incoming lane drops his own voice coming back from the call).
    @ObservationIgnored private let ownTalk = OwnTalkLog()
    @ObservationIgnored let supertonicStore = SupertonicModelStore()
    @ObservationIgnored private lazy var supertonicEngine = SupertonicEngine(modelDirectory: supertonicStore.directory)
    /// The synthesizer of the running call, so a voice change applies at once.
    @ObservationIgnored private var liveSynth: PonteSpeechSynth?
    @ObservationIgnored private var neuralAutoAttempted = false

    func availableVoices(for lang: Lang) -> [SpeechVoice] {
        PonteSpeechSynth.voices(for: lang, neuralReady: neuralVoicesReady)
    }

    /// The female/male switch of a language's voice (voice_rules: vo_switch_gender, vo_pick_gender):
    /// pt-BR / en-US is the voice in the call, ru the voice in the owner's headphones.
    func voiceGender(_ lang: Lang) -> Int {
        let voices = availableVoices(for: lang)
        let stored: String
        switch lang {
        case .ptBR: stored = voicePT
        case .enUS: stored = voiceEN
        case .ru: stored = voiceRU
        }
        let id = SpeechRules.genderReadsStored(storedEmpty: stored.isEmpty) ? stored : (voices.first?.id ?? "")
        if let voice = voices.first(where: { $0.id == id }) {
            return SpeechRules.switchGender(voice.gender)
        }
        let sid = SpeechRules.supertonicSid(identifierUTF8: Array(id.utf8))
        if sid >= 0 {
            return SpeechRules.switchGender(SpeechRules.neuralGender(sid: sid))
        }
        return SpeechRules.switchGender(SpeechRules.genderUnspecified)
    }

    func setVoiceGender(_ gender: Int, _ lang: Lang) {
        let voices = availableVoices(for: lang)
        let index = SpeechRules.pickGender(genders: voices.map(\.gender), want: gender)
        guard index >= 0 else { return }
        switch lang {
        case .ptBR: voicePT = voices[index].id
        case .enUS: voiceEN = voices[index].id
        case .ru: voiceRU = voices[index].id
        }
    }

    /// Whether a voice of this gender is installed for the language.
    func hasVoice(_ gender: Int, _ lang: Lang) -> Bool {
        SpeechRules.pickGender(genders: availableVoices(for: lang).map(\.gender), want: gender) >= 0
    }
    var voiceRU: String {
        didSet {
            defaults.set(voiceRU, forKey: PrefKey.voiceRU)
            liveSynth?.voiceIdentifiers = voiceMap   // the next phrase already speaks with the new voice
        }
    }
    var speakRussian: Bool {
        didSet {
            defaults.set(speakRussian, forKey: PrefKey.speakRussian)
            incomingLane?.speechOutputEnabled = speakRussian
        }
    }
    /// «Слышать их»: the call app stays audible on the Mac; off = only the Russian voice (audio_rules: au_tap_mute_behavior).
    var hearOriginal: Bool {
        didSet {
            defaults.set(hearOriginal, forKey: PrefKey.hearOriginal)
            incomingTap?.hearOriginal = hearOriginal
        }
    }
    /// Whether «Слышать их» can change anything: the tap of all Mac audio never mutes.
    var canMuteOriginal: Bool {
        AudioRules.tapMuteBehavior(isGlobal: source.target == .systemExceptSelf, hearOriginal: false) != AudioRules.tapMuteUnmuted
    }
    var translatorKind: TranslatorKind { didSet { defaults.set(translatorKind.rawValue, forKey: PrefKey.translator) } }
    var glossary: [GlossaryTerm] {
        didSet {
            defaults.set(GlossaryTerm.encode(glossary), forKey: PrefKey.glossary)
            incomingLane?.glossary = glossary
            outgoingLane?.glossary = glossary
            updateClaudeGlossary()
        }
    }
    var outgoingMode: CaptureMode {
        didSet {
            defaults.set(outgoingMode.rawValue, forKey: PrefKey.outgoingMode)
            outgoingLane?.mode = outgoingMode
            updatePushToTalk()
        }
    }
    var pttKey: PTTKey {
        didSet {
            defaults.set(pttKey.rawValue, forKey: PrefKey.pttKey)
            ptt.key = pttKey
        }
    }
    var fontSize: Double { didSet { defaults.set(fontSize, forKey: PrefKey.fontSize) } }
    var overlayVisible: Bool {
        didSet {
            defaults.set(overlayVisible, forKey: PrefKey.overlayVisible)
            updateOverlay()
        }
    }
    var setupCompleted: Bool { didSet { defaults.set(setupCompleted, forKey: PrefKey.setupCompleted) } }
    /// «Показывать при запуске» of the checklist «Перед звонком».
    var checklistOnLaunch: Bool { didSet { defaults.set(checklistOnLaunch, forKey: PrefKey.checklistOnLaunch) } }
    var themePref: PonteThemePref {
        didSet {
            defaults.set(Int(themePref.rawValue), forKey: PrefKey.theme)
            applyAppAppearance()
        }
    }
    var systemDark: Bool = AppModel.readSystemDark() {
        didSet {
            if themePref == .system { applyAppAppearance() }
        }
    }
    var reduceTransparency: Bool = NSWorkspace.shared.accessibilityDisplayShouldReduceTransparency
    var increaseContrast: Bool = NSWorkspace.shared.accessibilityDisplayShouldIncreaseContrast

    var resolvedThemeCode: Int32 {
        AppRules.resolvedTheme(pref: themePref.rawValue, systemDark: systemDark, launchOverride: launch.appearanceCode)
    }

    var zenPalette: ZenPalette {
        ZenPalette(themeCode: resolvedThemeCode, reduceTransparency: reduceTransparency, increaseContrast: increaseContrast)
    }

    var resolvedColorScheme: ColorScheme {
        resolvedThemeCode == AppRules.THEME_LIGHT ? .light : .dark
    }

    func cycleTheme() {
        let nextCode = AppRules.nextThemePref(pref: themePref.rawValue, resolvedTheme: resolvedThemeCode)
        if let next = PonteThemePref(rawValue: nextCode) {
            themePref = next
        }
    }

    func applyAppAppearance() {
        let isDark = resolvedThemeCode != AppRules.THEME_LIGHT
        if let app = NSApp {
            app.appearance = NSAppearance(named: isDark ? .darkAqua : .aqua)
        }
        overlay?.updateAppearance(isDark)
    }

    private static func readSystemDark() -> Bool {
        UserDefaults.standard.string(forKey: "AppleInterfaceStyle") == "Dark"
    }

    // MARK: Session

    var runState: RunState = .idle
    var lines: [ConversationLine] = []
    var incomingPartial = ""
    var outgoingPartial = ""
    var incomingSpeaking = false
    var outgoingSpeaking = false
    /// «Пауза голоса в звонок»: the outgoing lane stops listening and speaking.
    var voicePaused = false { didSet { outgoingLane?.isPaused = voicePaused } }
    /// «Свой голос»: the microphone goes into the call as it is; your speech is not translated.
    var ownVoice = false {
        didSet {
            guard ownVoice != oldValue else { return }
            outgoingLane?.setOwnVoice(ownVoice)
            log.info("own voice \(self.ownVoice, privacy: .public)")
        }
    }
    var talkKeyHeld = false
    /// Outgoing lines the owner typed («Сказать»): TextRules.lineMarker puts a keyboard on them.
    var typedLineIDs: Set<UUID> = []
    /// The text field of «Я → по-португальски» has the focus (TextRules.commandReturn).
    var textFieldFocused = false
    var pttIsGlobal = false
    var lastLatency: TimeInterval?
    var callStartedAt: Date?
    var activeSourceName: String?
    var banner: Banner?
    var lastTranscriptURL: URL?
    var translatorInUse: String?

    // MARK: Status row

    var sourceCheck: Check = .unknown
    var micCheck: Check = .unknown
    var sourceLevel: Float = 0
    var micLevel: Float = 0
    /// AppRules.TAP_* of the incoming process tap (TAP_NONE for a test file).
    var sourceTapStatus = AppRules.TAP_IDLE
    var sourceTapDetail: String?
    /// AppRules.MIC_* of the outgoing microphone (MicSource's status; MIC_NONE until a source reports one).
    var micSourceStatus = AppRules.MIC_NONE
    private var everStarted = false
    private var lanesStarted: Int32 = 0
    private var lanesFailed: Int32 = 0
    /// Running lanes whose translator is not ready (they show originals only).
    private var translatorsFailed: Int32 = 0
    var preparingDefaultModels = false
    private(set) var speechModelsReadyLanguages: Set<Lang> = []
    var speechModelError: String?
    var packAvailability: [PackPair: Int32] = [:]
    var autoPackConfig: TranslationSession.Configuration?
    var activeAutoPack: PackPair?
    var neuralVoicesReady = false
    var neuralVoicesDownloading = false
    var neuralVoicesProgress: Double = 0
    var neuralVoicesError: String?
    var previewingLang: Lang?
    var neuralRuntimeAvailable: Bool { SupertonicRuntime.isAvailable }

    // MARK: Wizard

    var showWizard = false
    var wizardStep: WizardStep = .permissions
    /// The checklist «Перед звонком».
    var showChecklist = false

    /// The one sheet on screen: the wizard wins (AppRules.checklistOpens never opens the checklist over it).
    var sheet: MainSheet? {
        get { showWizard ? .wizard : showChecklist ? .checklist : nil }
        set {
            showWizard = newValue == .wizard
            showChecklist = newValue == .checklist
        }
    }

    init(launch: LaunchOptions = .current) {
        self.launch = launch
        let d = UserDefaults.standard
        sourceKey = d.string(forKey: PrefKey.source) ?? AppRules.SOURCE_SYSTEM_KEY
        var storedMic = d.string(forKey: PrefKey.micUID) ?? ""
        // Before «Автоматически» existed the stored microphone was set by the lead, not the owner: once, it
        // becomes automatic (ui_mic_migration).
        switch AppRules.micMigration(migrated: d.bool(forKey: PrefKey.micAutoMigrated), hasSetting: !storedMic.isEmpty) {
        case AppRules.MIGRATE_CLEAR:
            storedMic = ""
            d.removeObject(forKey: PrefKey.micUID)
            d.set(true, forKey: PrefKey.micAutoMigrated)
        case AppRules.MIGRATE_MARK:
            d.set(true, forKey: PrefKey.micAutoMigrated)
        default:
            break
        }
        micUID = storedMic
        headphonesUID = d.string(forKey: PrefKey.headphonesUID) ?? ""
        callOutputUID = d.string(forKey: PrefKey.callOutputUID) ?? ""
        let storedCallLang = Lang(rawValue: d.string(forKey: PrefKey.callLanguage) ?? "")
            ?? Lang(specCode: AppRules.DEFAULT_CALL_LANG)
        callLanguage = launch.callLanguage
            ?? Lang(specCode: AppRules.validCallLang(storedCallLang.specCode))
        voicePT = d.string(forKey: PrefKey.voicePT) ?? ""
        voiceEN = d.string(forKey: PrefKey.voiceEN) ?? ""
        voiceRU = d.string(forKey: PrefKey.voiceRU) ?? ""
        d.removeObject(forKey: PrefKey.peerSecret)   // 0.1.12 kept the code: a code is for one call only
        speakRussian = d.object(forKey: PrefKey.speakRussian) == nil ? AppRules.DEFAULT_SPEAK_RUSSIAN
            : d.bool(forKey: PrefKey.speakRussian)
        hearOriginal = d.object(forKey: PrefKey.hearOriginal) == nil ? AppRules.DEFAULT_HEAR_ORIGINAL
            : d.bool(forKey: PrefKey.hearOriginal)
        translatorKind = TranslatorKind(rawValue: d.string(forKey: PrefKey.translator) ?? "")
            ?? TranslatorKind(ruleCode: AppRules.DEFAULT_TRANSLATOR)
        glossary = GlossaryTerm.decode(d.string(forKey: PrefKey.glossary) ?? "[]")
        let storedMode = CaptureMode(rawValue: d.string(forKey: PrefKey.outgoingMode) ?? "")
            ?? CaptureMode(ruleCode: AppRules.DEFAULT_MODE)
        // Push-to-talk only (lane_rules: ln_lane_mode); a stored «Авто» is ignored.
        outgoingMode = CaptureMode(ruleCode: AppRules.laneMode(direction: AppRules.directionCode(.outgoing),
                                                               outgoingMode: storedMode.ruleCode))
        pttKey = PTTKey(rawValue: d.string(forKey: PrefKey.pttKey) ?? "") ?? PTTKey(ruleCode: AppRules.DEFAULT_PTT_KEY)
        fontSize = Double(AppRules.translationFontSize(stored: Int32(d.integer(forKey: PrefKey.fontSize))))
        overlayVisible = d.object(forKey: PrefKey.overlayVisible) == nil ? AppRules.DEFAULT_OVERLAY_VISIBLE
            : d.bool(forKey: PrefKey.overlayVisible)
        setupCompleted = d.bool(forKey: PrefKey.setupCompleted)
        checklistOnLaunch = d.object(forKey: PrefKey.checklistOnLaunch) == nil ? AppRules.DEFAULT_CHECKLIST_ON_LAUNCH
            : d.bool(forKey: PrefKey.checklistOnLaunch)
        let storedTheme = d.object(forKey: PrefKey.theme) == nil
            ? AppRules.DEFAULT_THEME : Int32(clamping: d.integer(forKey: PrefKey.theme))
        themePref = PonteThemePref(rawValue: AppRules.validThemePref(storedTheme)) ?? .dark
        applyAppAppearance()
        // Launch arguments for demos, screenshots and end-to-end checks (LaunchOptions):
        //   open dist/Ponte.app --args -PonteWizardStep 3 -PonteAutostart YES
        showWizard = AppRules.wizardShowOnLaunchInMode(setupCompleted: setupCompleted, forcedStep: launch.wizardStep,
                                                       testMode: launch.isTestMode)
        if let step = WizardStep(code: launch.wizardStep) { wizardStep = step }
        showChecklist = AppRules.checklistOpens(reason: AppRules.CKO_LAUNCH, showOnLaunch: checklistOnLaunch,
                                                wizardShown: showWizard, testMode: launch.isTestMode,
                                                autostart: launch.autostart)
        ptt.key = pttKey
        neuralVoicesReady = !launch.isTestMode && supertonicStore.isInstalled && SupertonicRuntime.isAvailable
        refreshCatalogs()
        if showChecklist { refreshListener() }
        defaultOutputObserver = deviceCatalog.observeDefaultOutput { [weak self] in
            MainActor.assumeIsolated {
                self?.rescueSystemOutput()
                self?.refreshDevices()
            }
        }
        devicesObserver = deviceCatalog.observeDevices { [weak self] in
            MainActor.assumeIsolated { self?.refreshCatalogs() }
        }
    }

    /// Called when the main window appears (windows can be created). Runs once.
    func appDidLaunchOnce() {
        guard activationObserver == nil else { return }
        launched = true
        updateOverlay()
        startPolling()
        if !launch.isTestMode {
            Task { await checkAndPrepareDefaultModels() }
            if neuralVoicesReady {
                Task { try? await makeSynth().preloadNeuralEngine() }
            } else if AppRules.autoDownloadsNeuralVoice(testMode: launch.isTestMode,
                                                         runtimeAvailable: neuralRuntimeAvailable,
                                                         neuralReady: neuralVoicesReady,
                                                         busy: neuralVoicesDownloading,
                                                         autoAttempted: neuralAutoAttempted) {
                Task { await downloadNeuralVoices() }
            }
        }
        activationObserver = NotificationCenter.default.addObserver(
            forName: NSApplication.didBecomeActiveNotification, object: nil, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated { self?.appBecameActive() }
        }
        if launch.isTestMode {
            log.info("test mode: incoming \(self.launch.incomingFile?.path ?? "tap", privacy: .public), outgoing \(self.launch.outgoingFile?.path ?? "mic", privacy: .public), sink \(self.launch.outgoingSink?.path ?? "-", privacy: .public)")
            installTerminationSignalHandler()
        }
        if launch.autostart {
            Task { await start() }
        }
        accessibilityObserver = NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.accessibilityDisplayOptionsDidChangeNotification, object: nil, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated {
                self?.reduceTransparency = NSWorkspace.shared.accessibilityDisplayShouldReduceTransparency
                self?.increaseContrast = NSWorkspace.shared.accessibilityDisplayShouldIncreaseContrast
            }
        }
        appearanceObserver = DistributedNotificationCenter.default().addObserver(
            forName: NSNotification.Name("AppleInterfaceThemeChangedNotification"), object: nil, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated {
                self?.systemDark = AppModel.readSystemDark()
            }
        }
        applyAppAppearance()
    }

    /// Test mode: `kill -TERM` quits like ⌘Q (stop, save the transcript), so scripts can end a run.
    /// Stops first, then terminates: calling terminate from inside this main-queue handler while a
    /// call runs would wait for the stop task on the very queue the handler is holding.
    private func installTerminationSignalHandler() {
        guard terminationSignal == nil else { return }
        signal(SIGTERM, SIG_IGN)
        let source = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
        source.setEventHandler { [weak self] in
            Task { @MainActor in
                await self?.prepareToQuit()
                NSApp.terminate(nil)
            }
        }
        source.resume()
        terminationSignal = source
    }

    private func appBecameActive() {
        refreshCatalogs()
        systemDark = Self.readSystemDark()
        reduceTransparency = NSWorkspace.shared.accessibilityDisplayShouldReduceTransparency
        increaseContrast = NSWorkspace.shared.accessibilityDisplayShouldIncreaseContrast
        applyAppAppearance()
        let granted = PushToTalkMonitor.hasGlobalPermission
        if granted != accessibilityGranted {
            accessibilityGranted = granted
            updatePushToTalk()
        }
        if launched && !launch.isTestMode && !showWizard && (!activeSpeechModelsReady || !activePacksInstalled) {
            Task { await checkAndPrepareDefaultModels() }
        }
    }

    // MARK: Derived

    var isRunning: Bool { runState == .running }
    var incomingLines: [ConversationLine] { lines.filter { $0.direction == .incoming } }
    var outgoingLines: [ConversationLine] { lines.filter { $0.direction == .outgoing } }
    /// The microphone chosen in the settings, if it is connected.
    var savedMicDevice: AudioDevice? { devices.first { $0.uid == micUID && AudioRules.isInput(channels: $0.inputChannels) } }
    /// AppRules.MICSRC_*: the setting, the automatic pick, or the system default (no microphone found).
    var micSource: Int32 {
        AppRules.micSource(hasSetting: !micUID.isEmpty, found: savedMicDevice != nil, hasAuto: autoMicDevice != nil)
    }
    /// Ponte's microphone (nil: the system default input).
    var micDevice: AudioDevice? {
        switch micSource {
        case AppRules.MICSRC_SAVED: savedMicDevice
        case AppRules.MICSRC_AUTO: autoMicDevice
        default: nil
        }
    }
    var headphonesDevice: AudioDevice? { devices.first { $0.uid == headphonesUID && AudioRules.isOutput(channels: $0.outputChannels) } }
    var inputDevices: [AudioDevice] {
        devices.filter { AudioRules.isMicChoice(inputChannels: $0.inputChannels, isBlackHole: AudioRules.isBlackHole(name: $0.name)) }
    }
    var outputDevices: [AudioDevice] { devices.filter { AudioRules.isOutput(channels: $0.outputChannels) } }
    /// «Мои наушники»: outputs other than BlackHole (device_rules: dv_is_headphones_choice).
    var headphoneChoices: [AudioDevice] {
        devices.filter {
            AudioRules.isHeadphonesChoice(outputChannels: $0.outputChannels, isBlackHole: AudioRules.isBlackHole(name: $0.name))
        }
    }

    /// Where the user hears things: chosen headphones or the system output.
    var listeningDevice: AudioDevice? {
        let headphones = headphonesDevice
        return AudioRules.ears(headphonesConnected: headphones != nil) == AudioRules.earsHeadphones ? headphones : defaultOutput
    }

    /// «Звук»: the outputs the owner can pick (device_rules: dv_is_hear_output).
    var hearOutputs: [AudioDevice] {
        devices.filter {
            AudioRules.isHearOutput(kind: deviceCatalog.kind(of: $0), outputChannels: $0.outputChannels,
                                    selectable: deviceCatalog.isSelectableOutput($0))
        }
    }

    /// The output the owner hears now: the system output.
    var hearOutputUID: String { defaultOutput?.uid ?? "" }

    /// Headphones get a headphones icon in the menu, the Mac's speakers a laptop, anything else a speaker.
    func hearIcon(_ device: AudioDevice) -> String {
        let kind = deviceCatalog.kind(of: device)
        if AudioRules.isHeadphonesLike(kind: kind) { return "headphones" }
        return kind == AudioRules.kindBuiltInSpeaker ? "laptopcomputer" : "hifispeaker"
    }

    /// Why the sound could not be moved (shown as an alert); nil when nothing to say.
    var hearNotice: String?

    /// Moves the call and the Russian voice to the output: it becomes the system output (the call app follows it),
    /// and the Russian voice follows the system output.
    func setHearOutput(uid: String) {
        guard let device = hearOutputs.first(where: { $0.uid == uid }), device.uid != hearOutputUID else { return }
        do {
            try deviceCatalog.setDefaultOutput(device)
            log.info("hear on \(device.name, privacy: .public)")
        } catch {
            log.error("hear on \(device.name, privacy: .public) failed: \(error.localizedDescription, privacy: .public)")
        }
        if AppRules.hearPickClearsHeadphones(hasSaved: !headphonesUID.isEmpty) { headphonesUID = "" }
        refreshCatalogs()
        if AppRules.hearPickFailed(systemIsPicked: defaultOutput?.id == device.id) {
            hearNotice = "macOS не переключил звук на «\(device.name)». Выберите это устройство в Пункте управления → Звук."
        }
    }

    /// The listening output decides the headphone warning, the checklist's headphones row and the automatic microphone.
    private func refreshSpeakerWarning() {
        let kind = listeningDevice.map { deviceCatalog.kind(of: $0) }
        let warning = kind.map { AudioRules.needsHeadphones(kind: $0) } ?? false
        if warning != speakerWarning { speakerWarning = warning }
        let like = kind.map { AudioRules.isHeadphonesLike(kind: $0) } ?? false
        if like != headphonesLike {
            headphonesLike = like
            updatePeerMic()
        }
        let auto = deviceCatalog.autoMic(in: devices, listening: listeningDevice)
        if auto != autoMicDevice { autoMicDevice = auto }
        // While a call runs, the echo guard follows the output the owner hears now (headphones dropped, «Звук»).
        if isRunning {
            let sealed = outputSealed
            echoGuard.setOutput(speakerOutput: AppRules.echoGuardApplies(
                                    speakerOutput: AppRules.echoOutput(speakerOutput: warning, outputSealed: sealed),
                                    micIsLive: echoMicIsLive),
                                sealed: sealed)
        }
    }

    /// The owner's ears are sealed from Ponte's microphone (lane_rules: ln_output_sealed): a jack headphone, or the
    /// headset whose own microphone Ponte uses. Otherwise the mic may hear the other Russians' voices.
    var outputSealed: Bool {
        // No output known: neither a sealed kind nor the mic's own headset.
        let output = listeningDevice
        let kind = output.map { deviceCatalog.kind(of: $0) }
        let mic = micDevice.flatMap { m in devices.firstIndex { $0.id == m.id } } ?? -1
        let out = output.flatMap { o in devices.firstIndex { $0.id == o.id } } ?? -1
        let headset = AudioRules.micIsOutputHeadset(names: devices.map(\.name), kinds: devices.map { deviceCatalog.kind(of: $0) },
                                                    micIndex: mic, outputIndex: out)
        return AppRules.outputSealed(echoRiskNone: kind.map { AudioRules.echoRisk(kind: $0) == AudioRules.echoNone } ?? false,
                                     micIsOutputHeadset: headset)
    }

    var source: SourceChoice { SourceChoice(key: sourceKey) }

    var sourceTitle: String {
        var id = ""
        if case .app(let bundleID) = source { id = bundleID }
        let running = audioApps.first { $0.bundleID == id }?.name
        let label = AudioRules.knownCallAppLabel(bundleID: id)
        switch AppRules.sourceTitle(isSystem: source == .system, hasRunningName: running != nil, hasLabel: label != nil) {
        case AppRules.TITLE_SYSTEM: return "Весь звук Мака"
        case AppRules.TITLE_RUNNING: return running ?? id
        case AppRules.TITLE_LABEL: return label ?? id
        default: return id
        }
    }

    /// Tooltip of «Звук источника».
    var sourceHelp: String {
        switch AppRules.sourceHelp(runState: runState.code, tapStatus: sourceTapStatus, sourceLight: sourceCheck.light) {
        case AppRules.HELP_IDLE:
            return "Идёт ли звук из выбранной программы"
        case AppRules.HELP_WAITING:
            return "Ждём звук: «\(activeSourceName ?? "")» ещё не выводит звук. Ponte подключится сам, когда начнётся звонок."
        case AppRules.HELP_FAILED:
            return "Не удалось подключиться к звуку: \(sourceTapDetail ?? "")"
        case AppRules.HELP_FILE:
            return "Тестовый режим: звук из файла \(launch.incomingFile?.lastPathComponent ?? "")"
        case AppRules.HELP_SILENCE:
            return Self.silenceText(activeSourceName)
        default:
            return "Звук из «\(activeSourceName ?? "")» идёт"
        }
    }

    nonisolated static func silenceText(_ name: String?) -> String {
        "Из «\(name ?? "источника")» приходит только тишина. Если собеседники говорят, а текста нет, — разрешите Ponte "
            + "запись системного звука: Системные настройки → Конфиденциальность и безопасность → Запись экрана и системного звука."
    }

    var blackHoleState: Int32 {
        AppRules.blackHoleState(found: blackHoleDevice != nil, driverOnDisk: blackHoleDriverOnDisk)
    }

    var blackHoleCheck: Check { Check(light: AppRules.blackHoleStateLight(state: blackHoleState)) }

    var activePackPairs: [PackPair] { PackPair.active(for: callLanguage) }

    var effectiveTranslatorChoice: Int32 {
        AppRules.translatorChoice(
            preferred: translatorKind.ruleCode,
            claudeAvailable: AppRules.probesClaude(preferred: translatorKind.ruleCode) && claudeAvailable)
    }

    var activeMissingPackPairs: [PackPair] {
        guard effectiveTranslatorChoice == AppRules.TR_APPLE else { return [] }
        return activePackPairs.filter {
            if let light = packAvailability[$0] { return light != AppRules.LIGHT_OK }
            return false
        }
    }

    var activePacksInstalled: Bool {
        guard effectiveTranslatorChoice == AppRules.TR_APPLE else { return true }
        return activePackPairs.allSatisfy { packAvailability[$0] == AppRules.LIGHT_OK }
    }

    var activeSpeechModelsReady: Bool {
        let langs = callLanguage == .ru ? [Lang.ru] : [callLanguage, .ru]
        return langs.allSatisfy { speechModelsReadyLanguages.contains($0) }
    }

    var modelsIssue: Int32 {
        AppRules.modelsIssue(
            runState: runState.code,
            busy: preparingDefaultModels || activeAutoPack != nil,
            speechDenied: Permissions.speech == .denied,
            missingPacks: Int32(activeMissingPackPairs.count),
            modelFailed: speechModelError != nil,
            everStarted: everStarted,
            lanesStarted: lanesStarted,
            lanesFailed: lanesFailed,
            translatorsFailed: translatorsFailed,
            modelsReady: activeSpeechModelsReady && activePacksInstalled)
    }

    var modelsCheck: Check {
        Check(light: AppRules.modelsIssueLight(issue: modelsIssue))
    }

    var modelsChipTitle: String {
        switch modelsIssue {
        case AppRules.MOD_BUSY: "Модели · загрузка…"
        case AppRules.MOD_NO_SPEECH_PERM: "Модели · доступ к речи"
        case AppRules.MOD_NO_PACKS: "Модели · скачать пакеты"
        case AppRules.MOD_FAILED: "Модели · ошибка"
        default: "Модели"
        }
    }

    var modelsChipHelp: String {
        switch modelsIssue {
        case AppRules.MOD_OK:
            return "Распознавание и перевод готовы на устройстве"
        case AppRules.MOD_BUSY:
            return "Подготовка моделей распознавания и языковых пакетов Apple"
        case AppRules.MOD_NO_SPEECH_PERM:
            return "Нет доступа к распознаванию речи — нажмите, чтобы открыть настройки"
        case AppRules.MOD_NO_PACKS:
            let pairs = activeMissingPackPairs.map { "\($0.from.title) → \($0.to.title)" }.joined(separator: ", ")
            return pairs.isEmpty
                ? "Не скачаны языковые пакеты перевода Apple — нажмите, чтобы скачать"
                : "Не скачаны пакеты Apple: \(pairs). Нажмите, чтобы скачать"
        case AppRules.MOD_FAILED:
            return speechModelError ?? "Ошибка модели распознавания или перевода — нажмите, чтобы исправить"
        default:
            return "Распознавание и перевод на устройстве — нажмите для проверки или установки"
        }
    }

    var modelsChipAction: (() -> Void)? {
        switch modelsIssue {
        case AppRules.MOD_OK, AppRules.MOD_BUSY: nil
        default: { [weak self] in self?.handleModelsChipTap() }
        }
    }

    func markSpeechModelReady(_ lang: Lang) {
        speechModelsReadyLanguages.insert(lang)
        if activeSpeechModelsReady { speechModelError = nil }
    }

    func refreshPackAvailabilityOnly() async {
        let availability = LanguageAvailability()
        var updated = packAvailability
        for pair in PackPair.all {
            let status = await availability.status(from: pair.from.language, to: pair.to.language)
            updated[pair] = AppRules.packLight(status: AppleTranslator.availabilityCode(status))
        }
        packAvailability = updated
    }

    func checkAndPrepareDefaultModels(forcePackPrompt: Bool = false) async {
        guard !launch.isTestMode else { return }
        modelPrepGeneration += 1
        let generation = modelPrepGeneration
        let targetLang = callLanguage
        let langs = targetLang == .ru ? [Lang.ru] : [targetLang, .ru]

        await refreshPackAvailabilityOnly()
        guard generation == modelPrepGeneration else { return }

        if AppRules.autoPreparesSpeech(testMode: launch.isTestMode, speechPerm: Permissions.speech.code) {
            let needsSpeech = langs.filter { !speechModelsReadyLanguages.contains($0) }
            if !needsSpeech.isEmpty {
                preparingDefaultModels = true
                speechModelError = nil
                for lang in needsSpeech {
                    if generation != modelPrepGeneration { break }
                    do {
                        try await AppleTranscriber(language: lang).prepare()
                        speechModelsReadyLanguages.insert(lang)
                    } catch {
                        if generation == modelPrepGeneration {
                            speechModelError = error.localizedDescription
                        }
                    }
                }
                if generation == modelPrepGeneration {
                    preparingDefaultModels = false
                }
            }
        }

        guard generation == modelPrepGeneration else { return }
        await refreshPackAvailabilityOnly()
        guard generation == modelPrepGeneration else { return }

        let missing = activeMissingPackPairs
        let alreadyPrompted = promptedPackLanguages.contains(targetLang)
        if (forcePackPrompt && !missing.isEmpty)
            || AppRules.autoDownloadsPacks(testMode: launch.isTestMode, wizardShown: sheet != nil,
                                          translatorChoice: effectiveTranslatorChoice,
                                          missingPacks: Int32(missing.count), alreadyPrompted: alreadyPrompted) {
            requestMissingActivePacks()
        }
    }

    func requestMissingActivePacks() {
        let missing = activeMissingPackPairs
        guard !missing.isEmpty else { return }
        promptedPackLanguages.insert(callLanguage)
        if activeAutoPack != nil {
            for pair in missing where pair != activeAutoPack && !pendingAutoPacks.contains(pair) {
                pendingAutoPacks.append(pair)
            }
            return
        }
        pendingAutoPacks = missing
        startNextAutoPack()
    }

    private func startNextAutoPack() {
        guard activeAutoPack == nil, !pendingAutoPacks.isEmpty else { return }
        let pair = pendingAutoPacks.removeFirst()
        activeAutoPack = pair
        let config = TranslationSession.Configuration(source: pair.from.language, target: pair.to.language)
        if autoPackConfig == config {
            autoPackConfig?.invalidate()
        } else {
            autoPackConfig = config
        }
    }

    func runAutoPackSession(_ session: TranslationSession) async {
        guard let pair = activeAutoPack else { return }
        do {
            try await session.prepareTranslation()
        } catch {
            log.warning("auto pack prepare \(pair.from.rawValue)->\(pair.to.rawValue) failed: \(error.localizedDescription, privacy: .public)")
        }
        await refreshPackAvailabilityOnly()
        activeAutoPack = nil
        if !pendingAutoPacks.isEmpty {
            Task { @MainActor [weak self] in
                self?.startNextAutoPack()
            }
        } else {
            autoPackConfig = nil
        }
    }

    func handleModelsChipTap() {
        let issue = modelsIssue
        switch issue {
        case AppRules.MOD_NO_PACKS:
            if promptedPackLanguages.contains(callLanguage) {
                openWizard(.packs)
            } else {
                requestMissingActivePacks()
            }
        case AppRules.MOD_NO_SPEECH_PERM, AppRules.MOD_FAILED:
            openWizard(WizardStep(code: AppRules.modelsIssueStep(issue: issue)) ?? .models)
        case AppRules.MOD_UNKNOWN:
            if Permissions.speech == .granted {
                Task { await checkAndPrepareDefaultModels(forcePackPrompt: true) }
            } else {
                openWizard(.permissions)
            }
        default:
            openWizard(.models)
        }
    }

    /// AppRules.LAT_* for the last phrase.
    var latencyColorCode: Int32 { AppRules.latencyColor(ms: lastLatency.map { millis($0) } ?? -1) }

    /// The «Свой голос» button works (AppRules.ownVoiceAvailable); pressing it asks AppRules.ownVoiceAfterToggle.
    var ownVoiceAvailable: Bool { AppRules.ownVoiceAvailable(running: isRunning, hasCallOutput: hasLiveCallOutput) }
    func toggleOwnVoice() {
        ownVoice = AppRules.ownVoiceAfterToggle(ownVoice: ownVoice, running: isRunning, hasCallOutput: hasLiveCallOutput)
    }
    /// The outgoing lane runs with a call output.
    private var hasLiveCallOutput: Bool {
        outgoingLane != nil && AppRules.hasCallOutput(hasBlackHole: blackHoleDevice != nil, hasSink: launch.outgoingSink != nil)
    }

    /// AppRules.buttonEnabled for one AppRules.BTN_* code.
    func enabled(_ button: Int32, busy: Bool = false) -> Bool {
        AppRules.buttonEnabled(button: button, runState: runState.code,
                               incomingLines: Int32(incomingLines.count), outgoingLines: Int32(outgoingLines.count),
                               hasBlackHole: blackHoleDevice != nil, busy: busy)
    }

    var claudeAvailable: Bool { claudeTranslator() != nil }

    func recheckClaude() {
        claudeChecked = false
        cachedClaude = nil
        _ = claudeTranslator()
    }

    private func claudeTranslator() -> ClaudeTranslator? {
        if !claudeChecked {
            cachedClaude = ClaudeTranslator()
            claudeChecked = true
            updateClaudeGlossary()
        }
        return cachedClaude
    }

    /// Claude gets each direction's side of the glossary in its prompt. The app-side
    /// replacement (GlossaryTerm.apply in the lane) runs for every engine.
    private func updateClaudeGlossary() {
        guard let claude = cachedClaude else { return }
        for lang in [Lang.ptBR, .enUS] {
            for direction in Direction.allCases {
                claude.setGlossary(GlossaryTerm.translatorGlossary(glossary, direction: direction),
                                   from: direction.source(callLang: lang), to: direction.target(callLang: lang))
            }
        }
    }

    private var voiceMap: [Lang: String] {
        var map: [Lang: String] = [:]
        if !voicePT.isEmpty { map[.ptBR] = voicePT }
        if !voiceEN.isEmpty { map[.enUS] = voiceEN }
        if !voiceRU.isEmpty { map[.ru] = voiceRU }
        return map
    }

    private func makeSynth() -> PonteSpeechSynth {
        PonteSpeechSynth(voiceIdentifiers: voiceMap, store: supertonicStore, engine: supertonicEngine)
    }

    func downloadNeuralVoices() async {
        guard SupertonicRuntime.isAvailable else {
            neuralVoicesError = "Библиотека sherpa-onnx недоступна в сборке"
            return
        }
        guard !neuralVoicesDownloading else { return }
        neuralAutoAttempted = true
        neuralVoicesDownloading = true
        neuralVoicesError = nil
        neuralVoicesProgress = 0
        do {
            try await supertonicStore.download { [weak self] progress in
                Task { @MainActor in
                    self?.neuralVoicesProgress = progress
                }
            }
            let ready = supertonicStore.isInstalled && SupertonicRuntime.isAvailable
            neuralVoicesReady = ready
            neuralVoicesProgress = ready ? 1.0 : 0
            if ready {
                try? await makeSynth().preloadNeuralEngine()
            }
        } catch {
            neuralVoicesError = error.localizedDescription
        }
        neuralVoicesDownloading = false
    }

    func previewVoice(lang: Lang) async {
        guard previewingLang == nil else { return }
        previewingLang = lang
        defer { previewingLang = nil }
        let phrase: String
        switch lang {
        case .ptBR: phrase = Self.testPhrase
        case .enUS: phrase = Self.testPhraseEN
        case .ru: phrase = "Привет! Это голос Ponte в ваших наушниках."
        }
        do {
            let buffers = try await makeSynth().synthesize(phrase, lang: lang)
            let player = DeviceAudioPlayer(device: headphonesDevice)
            await player.play(buffers)
        } catch {
            banner = Banner(kind: .warning, text: "Не удалось озвучить пример: \(error.localizedDescription)")
        }
    }

    // MARK: Catalogs

    func refreshCatalogs() {
        refreshDevices()
        audioApps = appCatalog.apps()
    }

    /// Watches the Mac's system output and HAL device changes (set up once in `init`).
    @ObservationIgnored private var defaultOutputObserver: AnyObject?
    @ObservationIgnored private var devicesObserver: AnyObject?

    /// The owner's ears are never the call's microphone (device_rules: dv_output_needs_rescue, owner 2026-10-14):
    /// when the system output becomes BlackHole or Ponte's tap, it moves at once to the headphones or the speakers.
    private func rescueSystemOutput() {
        guard let output = deviceCatalog.defaultOutput(),
              AudioRules.outputNeedsRescue(kind: deviceCatalog.kind(of: output)),
              let ears = deviceCatalog.rescueOutput() else { return }
        do {
            try deviceCatalog.setDefaultOutput(ears)
            PonteDiagnostics.log("system output was \(output.name) (the call microphone): moved to \(ears.name)")
        } catch {
            PonteDiagnostics.log("system output was \(output.name): moving to \(ears.name) FAILED \(error.localizedDescription)")
        }
    }

    /// Devices, the default output, the call output, the headphone warning and the automatic microphone.
    private func refreshDevices() {
        rescueSystemOutput()
        let onDisk = BlackHoleCheck.isDriverOnDisk()
        if onDisk != blackHoleDriverOnDisk { blackHoleDriverOnDisk = onDisk }
        let listed = deviceCatalog.devices()
        if listed != devices { devices = listed }
        let output = deviceCatalog.defaultOutput()
        if output != defaultOutput { defaultOutput = output }
        let chosen = devices.first { $0.uid == callOutputUID }
        let callOutput: AudioDevice?
        switch AppRules.deviceChoice(hasSetting: !callOutputUID.isEmpty, found: chosen != nil) {
        case AppRules.DEV_SAVED: callOutput = chosen
        default: callOutput = BlackHoleCheck.find(in: deviceCatalog)
        }
        if callOutput != blackHoleDevice {
            blackHoleDevice = callOutput
            if isRunning && launch.outgoingSink == nil {
                outgoingLane?.setPlayer(callOutput.map { DeviceAudioPlayer(device: $0) })
            }
        }
        clearNoBlackHoleBannerIfReady()
        refreshSpeakerWarning()
    }

    private func clearNoBlackHoleBannerIfReady() {
        let bhStep = WizardStep(code: AppRules.bannerStep(banner: AppRules.BAN_NO_BLACKHOLE))
        let bhShown = banner != nil && banner?.action == bhStep.map { Banner.Action.openWizard($0) }
        let hasCallOutput = AppRules.hasCallOutput(hasBlackHole: blackHoleDevice != nil, hasSink: launch.outgoingSink != nil)
        if AppRules.blackHoleBannerClears(shown: bhShown, hasCallOutput: hasCallOutput) {
            banner = nil
        }
    }

    func reloadCoreAudio() async {
        await performBlackHoleWork { await BlackHoleCheck.reloadCoreAudio() }
    }

    func runBlackHoleSetup() async {
        switch AppRules.blackHoleAction(state: blackHoleState, busy: reloadingCoreAudio) {
        case AppRules.BHA_INSTALL_AND_RELOAD:
            await performBlackHoleWork { await BlackHoleCheck.installAndReload() }
        case AppRules.BHA_RELOAD_ONLY:
            await reloadCoreAudio()
        default:
            return
        }
    }

    private func performBlackHoleWork(_ work: () async -> BlackHoleCheck.ReloadResult) async {
        guard !reloadingCoreAudio else { return }
        reloadingCoreAudio = true
        reloadCoreAudioError = nil
        let result = await work()
        reloadingCoreAudio = false
        switch result {
        case .reloaded:
            refreshCatalogs()
            refreshListener()
        case .cancelled:
            break
        case .failed(let message):
            reloadCoreAudioError = message
        }
    }

    // MARK: Checklist «Перед звонком»

    /// Who listens to BlackHole now, for the chosen source (AudioInputReaders.check).
    func refreshListener() {
        var target: String?
        if case .app(let bundleID) = source { target = bundleID }
        let present = AudioRules.pickBlackHoleIndex(names: devices.map(\.name), outputChannels: devices.map(\.outputChannels)) >= 0
        let check = AudioInputReaders.check(AudioInputReaders.snapshot(), targetBundleID: target, blackHolePresent: present)
        if check != listener { listener = check }
    }

    /// What the checklist shows.
    var checklistFacts: ChecklistFacts {
        ChecklistFacts(listenStatus: Int32(listener.status), listenAppName: listener.reader?.appName,
                       listenDeviceName: listener.reader?.device.name,
                       listenDeviceKind: listener.reader?.deviceKind ?? AudioRules.kindUnknown,
                       listeningName: listeningDevice?.name, headphonesLike: headphonesLike,
                       micName: micDevice?.name, micSource: micSource, pttKeyShort: pttKey.short,
                       blackHoleDriverOnDisk: blackHoleDriverOnDisk)
    }

    var checklistItems: [ChecklistItem] { Checklist.items(checklistFacts) }

    /// Opens the checklist (toolbar, menu, banner); never over the wizard.
    func openChecklist() {
        guard AppRules.checklistOpens(reason: AppRules.CKO_ASKED, showOnLaunch: checklistOnLaunch, wizardShown: showWizard,
                                      testMode: launch.isTestMode, autostart: launch.autostart) else { return }
        refreshCatalogs()
        refreshListener()
        showChecklist = true
    }

    /// «Начать»: closes the checklist and starts translation (only from idle).
    func startFromChecklist() {
        showChecklist = false
        if AppRules.checklistCanStart(runState: runState.code) { toggleRun() }
    }

    /// Opens the setup wizard on a step, in place of the checklist if it is open.
    func openWizard(_ step: WizardStep) {
        wizardStep = step
        sheet = .wizard
    }

    private func startPolling() {
        pollTask?.cancel()
        pollTask = Task { [weak self] in
            var tick: Int64 = 0
            while !Task.isCancelled {
                guard let self else { return }
                self.pollAudioStats()
                if AppRules.pollRefreshesCatalogs(tick: tick) { self.refreshCatalogs() }
                if AppRules.pollReadsListeners(tick: tick, sheetOpen: self.showChecklist, runState: self.runState.code) {
                    // The open checklist follows plugged headphones within a second, too.
                    if AppRules.listenerTickReadsDevices(sheetOpen: self.showChecklist) { self.refreshDevices() }
                    self.refreshListener()
                }
                self.pollListenerBanner()
                tick += 1
                try? await Task.sleep(for: .milliseconds(AppRules.POLL_INTERVAL_MS))
            }
        }
    }

    private func pollAudioStats() {
        outgoingLane?.expireOwnTalk(at: Date())
        let speaking = peerOn && peerVoices.speaking
        if speaking != peerSpeaking { peerSpeaking = speaking }
        let now = Date()
        let sinceStart = callStartedAt.map { millis(now.timeIntervalSince($0)) } ?? 0
        func since(_ date: Date?) -> Int64 { date.map { millis(now.timeIntervalSince($0)) } ?? -1 }

        let incoming = incomingLane?.audioStats
        let sourceCode = AppRules.sourceLight(runState: runState.code, laneActive: incomingLane != nil,
                                              tapStatus: sourceTapStatus, msSinceStart: sinceStart,
                                              msSinceBuffer: since(incoming?.lastBufferAt),
                                              msSinceSignal: since(incoming?.lastSignalAt))
        sourceCheck = Check(light: sourceCode)
        sourceLevel = AppRules.showsLevel(light: sourceCode) ? incoming?.level ?? 0 : 0

        let mic = AppModel.micStatus(runState: runState.code, stats: outgoingLane?.audioStats, micSource: micSourceStatus,
                                     callStartedAt: callStartedAt, now: now)
        micCheck = Check(light: mic.light)
        micLevel = mic.level

        if isRunning {
            // A translator not ready is tried again every LN_PREPARE_RETRY_MS (the rule decides; a ready one is left).
            for lane in [incomingLane, outgoingLane].compactMap({ $0 }) { lane.retryTranslatorIfNeeded() }
            // A recognition session that never got ready, or hears voice and answers nothing, is replaced (lane_rules).
            for lane in [incomingLane, outgoingLane].compactMap({ $0 }) { lane.checkSession() }
            translatorsFailed = Int32([incomingLane, outgoingLane].compactMap { $0 }.filter { $0.translatorError != nil }.count)
            // A pack macOS reported missing for a moment at launch is ready now: its banner goes by itself.
            if AppRules.packsBannerClears(shown: isPacksBannerShown, translatorsFailed: translatorsFailed) {
                banner = nil
                Task { await refreshPackAvailabilityOnly() }
            }
            clearNoBlackHoleBannerIfReady()
        }
        // The silence banner follows the source light: it goes as soon as a non-zero sample turns the light OK.
        let next = silenceWarning.banner(after: banner, sourceLight: sourceCode, sourceName: activeSourceName)
        if next != banner { banner = next }
    }

    /// The red banner of the listener row during a call (ListenerWarning).
    private func pollListenerBanner() {
        let mark = AppRules.listenerMark(listenStatus: Int32(listener.status))
        let facts = checklistFacts
        let next = listenerWarning.banner(after: banner, runState: runState.code, mark: mark, now: Date()) {
            Checklist.listenerText(facts)
        }
        if next != banner { banner = next }
    }

    /// «Микрофон» light and meter level from the outgoing lane's stats (nil: no outgoing lane) and the
    /// microphone's status (AppRules.MIC_*).
    nonisolated static func micStatus(runState: Int32, stats: LaneAudioStats?, micSource: Int32, callStartedAt: Date?,
                                      now: Date) -> (light: Int32, level: Float) {
        func since(_ date: Date?) -> Int64 { date.map { millis(now.timeIntervalSince($0)) } ?? -1 }
        let msSinceBuffer = since(stats?.lastBufferAt)
        let light = AppRules.micLight(runState: runState, laneActive: stats != nil, micStatus: micSource,
                                      msSinceStart: callStartedAt.map { millis(now.timeIntervalSince($0)) } ?? 0,
                                      msSinceListen: since(stats?.listeningSince), msSinceBuffer: msSinceBuffer)
        let level = AppRules.micShowsLevel(light: light, msSinceBuffer: msSinceBuffer) ? stats?.level ?? 0 : 0
        return (light, level)
    }

    // MARK: Process tap status

    /// AppAudioTapSource.Status → AppRules.TAP_* (+ the failure text). Called on the tap's queue.
    nonisolated static func tapCode(_ status: AppAudioTapSource.Status) -> (code: Int32, detail: String?) {
        switch status {
        case .idle: return (AppRules.TAP_IDLE, nil)
        case .waitingForApp: return (AppRules.TAP_WAITING, nil)
        case .capturing: return (AppRules.TAP_CAPTURING, nil)
        case .failed(let why): return (AppRules.TAP_FAILED, why)
        }
    }

    /// MicSource.Status → AppRules.MIC_*. Called on the source's queue.
    nonisolated static func micCode(_ status: MicSource.Status) -> Int32 {
        switch status {
        case .idle: return AppRules.MIC_IDLE
        case .capturing: return AppRules.MIC_CAPTURING
        case .restarting: return AppRules.MIC_RESTARTING
        case .failed: return AppRules.MIC_FAILED
        }
    }

    private func tapStatusChanged(_ code: Int32, _ detail: String?, from tap: AppAudioTapSource) {
        guard tap === incomingTap else { return }
        sourceTapStatus = code
        sourceTapDetail = detail
        log.info("source tap status \(code, privacy: .public) \(detail ?? "", privacy: .public)")
        pollAudioStats()
    }

    private func makeIncomingSource() -> AudioSource {
        if AppRules.sourceKind(hasTestFile: launch.incomingFile != nil) == AppRules.SOURCE_FILE, let url = launch.incomingFile {
            incomingTap = nil
            sourceTapStatus = AppRules.TAP_NONE
            return fileSource(url, direction: .incoming)
        }
        let tap = AppAudioTapSource(target: source.target)
        tap.hearOriginal = hearOriginal
        tap.onStatusChange = { [weak self, weak tap] status in
            let (code, detail) = AppModel.tapCode(status)
            Task { @MainActor in
                guard let self, let tap else { return }
                self.tapStatusChanged(code, detail, from: tap)
            }
        }
        incomingTap = tap
        sourceTapStatus = AppRules.TAP_IDLE
        return tap
    }

    /// Test mode: a file played in real time instead of a device, then silence (TestFileSource).
    private func fileSource(_ url: URL, direction: Direction) -> AudioSource {
        let file = TestFileSource(url: url)
        let log = self.log
        file.onFileEnd = {
            log.info("test file ended (\(direction.rawValue, privacy: .public)): \(url.lastPathComponent, privacy: .public)")
        }
        return file
    }

    // MARK: Start / stop

    var outgoingColumnTitle: String {
        callLanguage == .enUS ? "Я → по-английски" : "Я → по-португальски"
    }

    func toggleRun() {
        Task {
            switch AppRules.toggleRun(runState: runState.code) {
            case AppRules.TOGGLE_START: await start()
            case AppRules.TOGGLE_STOP: await stop()
            default: break
            }
        }
    }

    func start() async {
        guard AppRules.toggleRun(runState: runState.code) == AppRules.TOGGLE_START else { return }
        runState = .starting
        banner = nil
        ownVoice = false
        refreshCatalogs()
        lines.removeAll()
        typedLineIDs.removeAll()
        incomingPartial = ""
        outgoingPartial = ""
        lastLatency = nil
        lastTranscriptURL = nil
        memory.reset()
        callStartedAt = Date()
        activeSourceName = launch.incomingFile.map { "файл \($0.lastPathComponent)" } ?? sourceTitle
        everStarted = true
        lanesStarted = 0
        lanesFailed = 0
        translatorsFailed = 0
        silenceWarning.reset()
        listenerWarning.reset()
        sourceTapDetail = nil
        refreshListener()
        pollAudioStats()

        // The microphone prompt comes before the engine starts: MicSource refuses an undecided permission.
        let micIsLive = AppRules.sourceKind(hasTestFile: launch.outgoingFile != nil) == AppRules.SOURCE_LIVE
        if AppRules.requestsMicPermission(
            micIsLive: micIsLive, micDecision: AudioRules.micStartDecision(authorizationStatus: MicSource.permission.rawValue)) {
            _ = await MicSource.requestPermission()
        }

        let translator = makeTranslator()
        translatorInUse = translator.name
        let synth = makeSynth()
        liveSynth = synth
        echoMicIsLive = micIsLive
        let sealed = outputSealed
        let echoOutput = AppRules.echoGuardApplies(speakerOutput: AppRules.echoOutput(speakerOutput: speakerWarning, outputSealed: sealed),
                                                   micIsLive: micIsLive)
        echoGuard.configure(speakerOutput: echoOutput)
        echoGuard.setOutput(speakerOutput: echoOutput, sealed: sealed)
        let callOutput: AudioPlayer?
        switch AppRules.callOutput(hasSink: launch.outgoingSink != nil, hasBlackHole: blackHoleDevice != nil) {
        case AppRules.OUT_SINK: callOutput = launch.outgoingSink.map { WAVFileSink(url: $0) }
        case AppRules.OUT_DEVICE: callOutput = blackHoleDevice.map { DeviceAudioPlayer(device: $0) }
        default: callOutput = nil
        }
        let outgoingSource: AudioSource
        if !micIsLive, let url = launch.outgoingFile {
            outgoingMic = nil
            micSourceStatus = AppRules.MIC_NONE
            outgoingSource = fileSource(url, direction: .outgoing)
        } else {
            let mic = MicSource(device: micDevice)
            mic.onStatusChange = { [weak self, weak mic] status in
                let code = AppModel.micCode(status)
                Task { @MainActor in
                    guard let self, let mic, mic === self.outgoingMic else { return }
                    self.micSourceStatus = code
                    self.log.info("mic status \(code, privacy: .public)")
                    self.pollAudioStats()
                }
            }
            outgoingMic = mic
            micSourceStatus = AppRules.MIC_IDLE
            outgoingSource = mic
        }
        func mode(_ direction: Direction) -> CaptureMode {
            CaptureMode(ruleCode: AppRules.laneMode(direction: AppRules.directionCode(direction), outgoingMode: outgoingMode.ruleCode))
        }
        func speaks(_ direction: Direction) -> Bool {
            AppRules.laneSpeaks(direction: AppRules.directionCode(direction), speakRussian: speakRussian)
        }
        let activeCallLang = callLanguage
        let incoming = TranslationLane(
            direction: .incoming,
            callLang: activeCallLang,
            source: makeIncomingSource(),
            makeTranscriber: { AppleTranscriber(language: activeCallLang) },
            translator: translator,
            synth: synth,
            player: DeviceAudioPlayer(device: headphonesDevice),
            memory: memory,
            mode: mode(.incoming),
            speechOutputEnabled: speaks(.incoming))
        let outgoing = TranslationLane(
            direction: .outgoing,
            callLang: activeCallLang,
            source: outgoingSource,
            makeTranscriber: { AppleTranscriber(language: .ru) },
            translator: translator,
            synth: synth,
            player: callOutput,
            memory: memory,
            mode: mode(.outgoing),
            speechOutputEnabled: speaks(.outgoing))
        incoming.dropsPhrase = incomingPhraseFilter()
        for lane in [incoming, outgoing] {
            lane.glossary = glossary
            let direction = lane.direction
            lane.onEvent = { [weak self] event in self?.handle(event, from: direction) }
            let code = AppRules.directionCode(direction)
            if AppRules.laneVoicePause(direction: code) { lane.isPaused = voicePaused }
            if AppRules.laneEchoGuarded(direction: code) { lane.echoGuard = echoGuard }
        }

        var problems: [String] = []
        var translatorProblems: [String] = []
        var missingPacks: [Error] = []
        for (lane, title) in [(incoming, "Они → по-русски"), (outgoing, outgoingColumnTitle)] {
            do {
                try await lane.start()
                if lane.direction == .incoming { incomingLane = lane } else { outgoingLane = lane }
                attachPeer()
                lanesStarted += 1
                if let error = lane.translatorError {
                    translatorsFailed += 1
                    translatorProblems.append("\(title): \(describe(error))")
                    if isMissingPacks(error) { missingPacks.append(error) }
                }
            } catch {
                lanesFailed += 1
                problems.append("\(title): \(describe(error))")
                if isMissingPacks(error) { missingPacks.append(error) }
            }
        }

        runState = RunState(code: AppRules.runStateAfterStart(lanesStarted: lanesStarted))
        if incomingLane != nil { markSpeechModelReady(activeCallLang) }
        if outgoingLane != nil { markSpeechModelReady(.ru) }
        if isRunning { analysis.callStarted(self) }
        if !isRunning {
            callStartedAt = nil
            incomingTap = nil
            sourceTapStatus = AppRules.TAP_IDLE
            outgoingMic = nil
            micSourceStatus = AppRules.MIC_NONE
        }
        pollAudioStats()
        updatePushToTalk()
        // Test mode (-PonteOutgoingFile): the outgoing lane is push-to-talk only, so the file is
        // "spoken" with the talk key held, as a person would.
        if AppRules.testHoldsKey(running: isRunning, hasTestFile: launch.outgoingFile != nil) { setTalkKey(true) }

        let hasCallOutput = AppRules.hasCallOutput(hasBlackHole: blackHoleDevice != nil, hasSink: launch.outgoingSink != nil)
        let startBanner = AppRules.startBannerAfterStart(lanesFailed: lanesFailed, translatorsFailed: translatorsFailed,
                                                         packsMissing: !missingPacks.isEmpty, hasBlackHole: hasCallOutput,
                                                         speakerOutput: echoOutput)
        // Kind and wizard step come from AppRules; the texts are here.
        let kind = Banner.Kind(code: AppRules.bannerKind(banner: startBanner))
        let step = WizardStep(code: AppRules.bannerStep(banner: startBanner))
        switch startBanner {
        case AppRules.BAN_NO_PACKS:
            for error in missingPacks {
                if case PonteSpeechError.translationAssetsMissing(let from, let to) = error {
                    packAvailability[PackPair(from: from, to: to)] = AppRules.LIGHT_UNKNOWN
                }
            }
            banner = packsBanner(missingPacks)
            Task { await refreshPackAvailabilityOnly() }
            if !launch.isTestMode { requestMissingActivePacks() }
        case AppRules.BAN_NO_TRANSLATOR:
            banner = Banner(kind: kind,
                            text: "Речь распознаётся, но перевод недоступен.\n" + translatorProblems.joined(separator: "\n"),
                            action: step.map { .openWizard($0) }, actionTitle: "Открыть мастер")
        case AppRules.BAN_FAILED_PACKS, AppRules.BAN_FAILED_OTHER:
            banner = Banner(kind: kind, text: problems.joined(separator: "\n"),
                            action: step.map { .openWizard($0) }, actionTitle: "Открыть мастер")
        case AppRules.BAN_NO_BLACKHOLE:
            let langWord = activeCallLang == .enUS ? "на английский" : "на португальский"
            if blackHoleState == AppRules.BH_NEEDS_RELOAD {
                banner = Banner(kind: kind,
                                text: "BlackHole установлен, но звуковая служба macOS ещё не перезапущена: перевод \(langWord) пока не идёт в звонок.",
                                action: step.map { .openWizard($0) }, actionTitle: "Перезапустить звук")
            } else {
                banner = Banner(kind: kind,
                                text: "BlackHole не найден: перевод \(langWord) виден здесь, но в звонок не идёт.",
                                action: step.map { .openWizard($0) }, actionTitle: "Как установить")
            }
        case AppRules.BAN_SPEAKERS:
            banner = Banner(kind: kind,
                            text: "Звук идёт в динамики Мака. Микрофон услышит собеседников — наденьте наушники.")
        default:
            break
        }
    }

    func stop() async {
        guard AppRules.toggleRun(runState: runState.code) == AppRules.TOGGLE_STOP else { return }
        runState = .stopping
        ownVoice = false
        ptt.stop()
        talkKeyHeld = false
        ownTalk.setHeld(false, at: Date())
        pttIsGlobal = false
        await incomingLane?.stop()
        await outgoingLane?.stop()
        incomingLane = nil
        outgoingLane = nil
        incomingTap = nil
        sourceTapStatus = AppRules.TAP_IDLE
        outgoingMic = nil
        micSourceStatus = AppRules.MIC_NONE
        incomingSpeaking = false
        outgoingSpeaking = false
        incomingPartial = ""
        outgoingPartial = ""
        echoGuard.configure(speakerOutput: false)
        runState = .idle
        pollAudioStats()
        if AppRules.autosaveOnStop(lines: Int32(lines.count)) { saveTranscript() }
        analysis.callStopped(self)
    }

    /// Stops cleanly before the app quits (and saves the transcript).
    func prepareToQuit() async {
        analysis.quitting = true   // Stop starts no report (AnalysisRules.reportOnStop): the app is about to exit
        await stop()
        if peerOn {
            setPeer(on: false)   // the goodbye goes out on the link queue; give it a moment before the app exits
            try? await Task.sleep(for: .milliseconds(PeerRules.quitWaitMs))
        }
        await analysis.finishForQuit()   // an unsaved report to a file; one being written gets a short wait
        if let defaultOutputObserver {
            deviceCatalog.stopObserving(defaultOutputObserver)
            self.defaultOutputObserver = nil
        }
        if let devicesObserver {
            deviceCatalog.stopObserving(devicesObserver)
            self.devicesObserver = nil
        }
    }

    /// Apple on the device; Claude only when chosen and its key exists (then Apple is the fallback).
    /// Speech never goes to the cloud unless the owner picked Claude.
    private func makeTranslator() -> Translator {
        let probe = AppRules.probesClaude(preferred: translatorKind.ruleCode)
        let choice = AppRules.translatorChoice(preferred: translatorKind.ruleCode,
                                               claudeAvailable: probe && claudeTranslator() != nil)
        let claude = choice == AppRules.TR_CLAUDE ? claudeTranslator() : nil
        return RoutingTranslator(apple: AppleTranslator(), claude: claude, preferClaude: claude != nil)
    }

    private func isMissingPacks(_ error: Error) -> Bool {
        if case PonteSpeechError.translationAssetsMissing = error { return true }
        return false
    }

    private var isPacksBannerShown: Bool {
        guard let action = banner?.action else { return false }
        if action == .downloadPacks { return true }
        let packsStep = WizardStep(code: AppRules.bannerStep(banner: AppRules.BAN_NO_PACKS))
        return action == packsStep.map { Banner.Action.openWizard($0) }
    }

    /// «Перевод не работает: не скачаны пакеты …» with direct 1-click download.
    private func packsBanner(_ errors: [Error]) -> Banner {
        var pairs: [String] = []
        for error in errors {
            if case PonteSpeechError.translationAssetsMissing(let from, let to) = error {
                let pair = "«\(from.title) → \(to.title)»"
                if !pairs.contains(pair) { pairs.append(pair) }
            }
        }
        let which = pairs.isEmpty ? "" : " " + pairs.joined(separator: ", ")
        return Banner(kind: Banner.Kind(code: AppRules.bannerKind(banner: AppRules.BAN_NO_PACKS)),
                      text: "Перевод не работает: не скачаны языковые пакеты Apple\(which). Речь распознаётся, "
                          + "оригинал виден. Нажмите «Скачать сейчас» — после загрузки перевод включится сам.",
                      action: .downloadPacks, actionTitle: "Скачать сейчас")
    }

    private func describe(_ error: Error) -> String {
        if case PonteSpeechError.translationAssetsMissing(let from, let to) = error {
            return "не скачан языковой пакет перевода \(from.rawValue) → \(to.rawValue)"
        }
        if let audio = error as? PonteAudioError {
            switch audio {
            case .permissionRequired(.microphone), .permissionDenied(.microphone):
                return "нет доступа к микрофону. Разрешите его: Системные настройки → Конфиденциальность и безопасность → Микрофон."
            case .deviceNotFound(let name):
                return "устройство «\(name)» не подключено"
            default:
                return audio.description
            }
        }
        return error.localizedDescription
    }

    // MARK: Lane events

    private func handle(_ event: LaneEvent, from direction: Direction) {
        switch event {
        case .partial(let text):
            if direction == .incoming { incomingPartial = text } else { outgoingPartial = text }
        case .phrase(let line):
            lines.append(line)
        case .translated(let line):
            if let index = lines.lastIndex(where: { $0.id == line.id }) {
                lines[index] = line
            } else {
                lines.append(line)
            }
            if let latency = line.latency { lastLatency = latency }
        case .translationFailed(let error):
            // The start banner may say it already; show it again only if it was closed.
            let text = "Перевод: \(describe(error))"
            switch AppRules.translationErrorBanner(missingPacks: isMissingPacks(error),
                                                   packsBannerShown: isPacksBannerShown,
                                                   sameTextShown: banner?.text == text) {
            case AppRules.TEB_PACKS: banner = packsBanner([error])
            case AppRules.TEB_WARNING: banner = Banner(kind: .warning, text: text)
            default: break
            }
        case .speaking(let on):
            if direction == .incoming { incomingSpeaking = on } else { outgoingSpeaking = on }
            if AppRules.laneEchoSource(direction: AppRules.directionCode(direction)) { echoGuard.setSpeaking(on, at: Date()) }
        case .problem(let text):
            banner = Banner(kind: .warning, text: text)
        case .voiceOut(let text, let playing, let at):
            // Only a voice that plays into the call: neither this Ponte (its voice echoed back by the far side) nor the
            // other Russians' Pontes may translate it.
            guard AppRules.laneVoiceInCall(direction: AppRules.directionCode(direction)) else { return }
            let kind = text == nil ? PeerRules.voiceOwn : PeerRules.voiceTTS
            let state = playing ? PeerRules.voiceStart : PeerRules.voiceEnd
            selfWindows.record(sender: 0, kind: kind, state: state, text: text ?? "", at: at)
            peerLink?.sendVoice(kind: kind, state: state, text: text ?? "", at: at)
        }
    }

    // MARK: «Русские в звонке»

    /// The code only the Russians share (PeerRules.secretNormalized, shown as abcd-efgh-jkmn); the room and the key
    /// of the link come from it. Never the Meet code: every participant of the call has that one.
    /// Kept only while Ponte runs (never stored): a code is for one call, «Создать код» makes the next one.
    var peerSecret = ""
    /// The link is on (the owner pressed «Подключиться»).
    private(set) var peerOn = false
    /// «Мой голос русским» off: the other Russians do not hear the owner.
    var peerMuted = false { didSet { updatePeerMic() } }
    private(set) var peerStatus = PeerRules.statusOff
    private(set) var peerCount = 0
    /// Connections the relay counts in the room, this one included (-1: unknown).
    private(set) var peerMembers = -1
    /// Someone in the room never announced himself (PeerRules.unknownListener).
    private(set) var peerListener = false
    /// The room was full: the link tries again until a seat is free.
    private(set) var peerRoomFull = false
    /// Another Russian's voice is playing in the owner's ears now.
    private(set) var peerSpeaking = false
    /// Why the link could not start or stopped (shown in the panel); nil when nothing to say.
    var peerNotice: String?

    @ObservationIgnored private var peerLink: PeerLink?
    @ObservationIgnored private let peerVoices = PeerVoices()
    @ObservationIgnored private let peerWindows = PeerWindows()
    /// This Ponte's own voice into the call (sender 0): the far side may echo it back (pe_is_peer_voice).
    @ObservationIgnored private let selfWindows = PeerWindows()
    @ObservationIgnored private let peerMic = PeerMicGate()

    /// The relay (Info.plist PonteRelayURL; the defaults key peerRelayURL overrides it for tests).
    private var peerRelayURL: URL? {
        let text = defaults.string(forKey: PrefKey.peerRelayURL)
            ?? Bundle.main.object(forInfoDictionaryKey: "PonteRelayURL") as? String ?? ""
        return URL(string: text)
    }

    /// «Создать код»: a new random code from PeerRules.secretAlphabet, shown in groups.
    func newPeerSecret() {
        // SystemRandomNumberGenerator is the system's cryptographic generator; randomElement() picks without bias.
        var random = SystemRandomNumberGenerator()
        let alphabet = PeerRules.secretAlphabet
        let code = (0..<PeerRules.secretLength).compactMap { _ in alphabet.randomElement(using: &random) }
        peerSecret = PeerRules.secretDisplay(String(decoding: code, as: UTF8.self))
        peerNotice = nil
    }

    /// «Подключиться» / «Отключиться».
    func setPeer(on: Bool) {
        peerNotice = nil
        if on {
            guard let secret = PeerRules.secretNormalized(peerSecret) else {
                peerNotice = "Нужен код русских из 12 знаков. Нажмите «Создать код» и отправьте его второму русскому (не португальцу)."
                return
            }
            guard let relay = peerRelayURL else {
                peerNotice = "Не задан адрес сервера связи."
                return
            }
            peerSecret = PeerRules.secretDisplay(secret)
            peerLink?.stop()
            let link = PeerLink(relay: relay, secret: secret)
            let windows = peerWindows, voices = peerVoices, echo = echoGuard
            voices.setDevice(headphonesDevice)
            voices.onPlay = { echo.notePeerAudio(at: Date()) }
            link.onStatus = { [weak self, weak link] status, count, members in
                MainActor.assumeIsolated {
                    guard let self, let link, self.peerLink === link else { return }
                    self.peerStatus = status
                    self.peerCount = count
                    self.peerMembers = members
                    self.updatePeerMic()
                }
            }
            link.onListener = { [weak self, weak link] listener in
                MainActor.assumeIsolated {
                    guard let self, let link, self.peerLink === link else { return }
                    self.peerListener = listener
                }
            }
            link.onRoomFull = { [weak self, weak link] full in
                MainActor.assumeIsolated {
                    guard let self, let link, self.peerLink === link else { return }
                    self.peerRoomFull = full
                    self.peerNotice = full ? "В этой комнате уже \(PeerRules.maxPeers) участников. Пробуем снова каждые \(PeerRules.roomFullRetryMs / 1000) секунд; можно создать новый код." : nil
                }
            }
            link.onVoice = { windows.record($0) }
            link.onAudio = { sender, buffer in voices.play(buffer, from: sender) }
            link.onPeerGone = { sender in
                windows.close(sender: sender)
                voices.remove(sender)
            }
            peerLink = link
            peerOn = true
            peerRoomFull = false
            peerMembers = -1
            peerListener = false
            link.start()
            PonteDiagnostics.log("peer link on")
        } else {
            peerLink?.stop()
            peerLink = nil
            peerVoices.stopAll()
            peerWindows.removeAll()
            peerOn = false
            peerStatus = PeerRules.statusOff
            peerCount = 0
            peerMembers = -1
            peerListener = false
            PonteDiagnostics.log("peer link off")
        }
        attachPeer()
    }

    /// The running lanes follow the link: the outgoing lane's microphone also goes to the other Russians.
    private func attachPeer() {
        let mic = peerMic
        incomingLane?.dropsPhrase = incomingPhraseFilter()
        outgoingLane?.setPeerSink(peerLink == nil ? nil : { buffer, voice in mic.push(buffer, voice: voice) })
        updatePeerMic()
    }

    /// What the incoming lane must not translate: the owner's own voice coming back from the call, with the talk key
    /// (ln_own_talk_drops) or «Свой голос», and his Ponte's Portuguese voice echoed back (both pe_is_peer_voice over
    /// selfWindows); with «Русские в звонке», another Ponte's voice (pe_is_peer_voice over peerWindows).
    private func incomingPhraseFilter() -> (String, Date, Date) -> Bool {
        let ownTalk = self.ownTalk, mine = selfWindows
        let windows: PeerWindows? = peerLink == nil ? nil : peerWindows
        return { text, start, end in
            AppRules.phraseDropped(ownTalk: ownTalk.drops(start: start, end: end),
                                   ownWindows: mine.isPeerVoice(text, start: start, end: end),
                                   linkOn: windows != nil,
                                   peerWindows: windows?.isPeerVoice(text, start: start, end: end) ?? false)
        }
    }

    private func updatePeerMic() {
        peerMic.update(link: peerLink, linkUp: PeerRules.linkUp(status: peerStatus), muted: peerMuted,
                       headphonesLike: headphonesLike, keyHeld: talkKeyHeld)
    }

    // MARK: Controls

    func replayLast(_ direction: Direction) {
        (direction == .incoming ? incomingLane : outgoingLane)?.replayLast()
    }

    /// TextRules.SUBMIT_* for the text in the field.
    func textCheck(_ text: String) -> Int32 {
        TextRules.submitCheck(running: isRunning, hasLane: outgoingLane != nil, text: text)
    }

    /// «Сказать»: the outgoing lane translates the typed text and says it into the call, like a spoken
    /// phrase but without the talk key. Returns TextRules.SUBMIT_* (the field clears on SUBMIT_OK).
    @discardableResult
    func sayText(_ text: String) -> Int32 {
        let check = textCheck(text)
        guard TextRules.sayEnabled(check: check), let lane = outgoingLane else { return check }
        typedLineIDs.formUnion(lane.speakText(text))
        return check
    }

    /// TextRules.MARK_* of a transcript line.
    func lineMarker(_ line: ConversationLine) -> Int32 {
        TextRules.lineMarker(typed: typedLineIDs.contains(line.id))
    }

    func setTalkKey(_ held: Bool) {
        guard talkKeyHeld != held else { return }
        talkKeyHeld = held
        ownTalk.setHeld(held, at: Date())
        outgoingLane?.setKeyHeld(held)
        updatePeerMic()
    }

    private func updatePushToTalk() {
        let scope = AppRules.pttScope(running: isRunning, mode: outgoingMode.ruleCode,
                                      accessibilityGranted: accessibilityGranted)
        ptt.key = pttKey
        ptt.onChange = { [weak self] held in self?.setTalkKey(held) }
        ptt.apply(scope: scope)
        pttIsGlobal = ptt.isGlobal
    }

    func requestAccessibility() {
        PushToTalkMonitor.requestGlobalPermission()
        Permissions.openPrivacySettings("Privacy_Accessibility")
    }

    // MARK: Transcript

    @discardableResult
    func saveTranscript() -> URL? {
        guard !lines.isEmpty else {
            banner = Banner(kind: .info, text: "Стенограмма пуста: фраз ещё не было.")
            return nil
        }
        do {
            let startedMs = AppRules.transcriptStartedMs(callStartMs: callStartedAt.map { AppRules.millis($0.timeIntervalSince1970) },
                                                         firstLineMs: AppRules.millis(lines[0].at.timeIntervalSince1970))
            let url = try TranscriptExporter.write(lines: lines, startedAt: Date(timeIntervalSince1970: Double(startedMs) / 1000),
                                                   endedAt: AppRules.transcriptHasEnd(runState: runState.code) ? Date() : nil,
                                                   sourceName: activeSourceName,
                                                   to: launch.transcriptDir ?? TranscriptExporter.defaultFolder)
            lastTranscriptURL = url
            log.info("transcript saved: \(url.path, privacy: .public)")
            banner = Banner(kind: .info, text: "Стенограмма сохранена: \((url.path as NSString).abbreviatingWithTildeInPath)",
                            action: .reveal(url), actionTitle: "Показать")
            return url
        } catch {
            banner = Banner(kind: .error, text: "Не удалось сохранить стенограмму: \(error.localizedDescription)")
            return nil
        }
    }

    func perform(_ action: Banner.Action) {
        switch action {
        case .openWizard(let step):
            openWizard(step)
        case .reveal(let url):
            NSWorkspace.shared.activateFileViewerSelecting([url])
        case .accessibility:
            requestAccessibility()
        case .privacySettings(let anchor):
            Permissions.openPrivacySettings(anchor)
        case .openChecklist:
            openChecklist()
        case .downloadPacks:
            requestMissingActivePacks()
        }
    }

    // MARK: Overlay

    private func updateOverlay() {
        if overlayVisible {
            if overlay == nil { overlay = SubtitleOverlayController(model: self) }
            overlay?.updateAppearance(zenPalette.isDark)
            overlay?.show()
        } else {
            overlay?.hide()
        }
    }

    // MARK: Test phrase (wizard)

    static let testPhrase = "Olá! Aqui é o Ponte, o tradutor do Dmitrii. Vocês estão me ouvindo bem?"
    static let testPhraseEN = "Hello! This is Ponte, Dmitrii's translator. Can you hear me clearly?"

    var currentTestPhrase: String {
        callLanguage == .enUS ? Self.testPhraseEN : Self.testPhrase
    }

    /// Speaks a test phrase in the active call language into the call output (BlackHole) or into the headphones.
    func playTestPhrase(intoCall: Bool) async throws {
        guard AppRules.testPhrasePossible(intoCall: intoCall, hasBlackHole: blackHoleDevice != nil) else {
            throw CocoaError(.featureUnsupported)
        }
        let synth = makeSynth()
        let buffers = try await synth.synthesize(currentTestPhrase, lang: callLanguage)
        let player = DeviceAudioPlayer(device: intoCall ? blackHoleDevice : headphonesDevice)
        await player.play(buffers)
    }
}
