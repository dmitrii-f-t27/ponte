import AppKit
import PonteAudio
import PonteCore
import SwiftUI

@main
struct PonteMain: App {
    @NSApplicationDelegateAdaptor(PonteAppDelegate.self) private var delegate
    @State private var model = AppModel()

    var body: some Scene {
        Window("Ponte", id: "main") {
            MainView()
                .environment(model)
                .zenTheme(model.zenPalette)
                .onAppear {
                    delegate.model = model
                    model.camera.start()
                }
        }
        .defaultSize(width: 1080, height: 700)
        .commands {
            CommandGroup(replacing: .newItem) {}
            CommandMenu("Звонок") {
                Button(model.isRunning ? "Стоп" : "Старт") { model.toggleRun() }
                    .keyboardShortcut(model.commandReturnShortcut(TextRules.CMDRET_RUN))
                    .disabled(!model.enabled(AppRules.BTN_START_STOP))
                Toggle("Пауза голоса в звонок", isOn: Binding(get: { model.voicePaused },
                                                               set: { model.voicePaused = $0 }))
                    .keyboardShortcut("p", modifiers: [.command, .shift])
                Toggle("Свой голос", isOn: Binding(get: { model.ownVoice }, set: { _ in model.toggleOwnVoice() }))
                    .keyboardShortcut("v", modifiers: [.command, .shift])
                    .disabled(!model.ownVoiceAvailable)
                Divider()
                Button("Сохранить стенограмму") { model.saveTranscript() }
                    .keyboardShortcut("s", modifiers: .command)
                    .disabled(!model.enabled(AppRules.BTN_SAVE_TRANSCRIPT))
                Toggle("Субтитры поверх окон", isOn: Binding(get: { model.overlayVisible },
                                                             set: { model.overlayVisible = $0 }))
                    .keyboardShortcut("t", modifiers: [.command, .shift])
                Divider()
                Button("Перед звонком…") { model.openChecklist() }
                    .keyboardShortcut("k", modifiers: [.command, .shift])
                Button("Мастер настройки…") { model.openWizard(.permissions) }
            }
            CommandMenu("Вид") {
                Button("Переключить тему") { model.cycleTheme() }
                Divider()
                Picker("Тема оформления", selection: $model.themePref) {
                    ForEach(PonteThemePref.allCases) { pref in
                        Text(pref.title).tag(pref)
                    }
                }
            }
        }

        Settings {
            SettingsView()
                .environment(model)
                .zenTheme(model.zenPalette)
        }
    }
}

final class PonteAppDelegate: NSObject, NSApplicationDelegate {
    @MainActor weak var model: AppModel?

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        NSApp.activate()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    /// Stops both lanes first so the transcript of a running call is saved; an unsaved call report goes to a file and
    /// the other Russians get a goodbye. However that goes, the app quits after AppRules.QUIT_WAIT_MAX_MS at most.
    @MainActor
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard let model, AppRules.quitWaits(runState: model.runState.code, analysisWork: model.analysis.quitHasWork,
                                            peerOn: model.peerOn) else {
            return .terminateNow
        }
        Task { @MainActor in
            let preparing = Task { @MainActor in await model.prepareToQuit() }
            if !(await waitAtMost(preparing, ms: AppRules.QUIT_WAIT_MAX_MS)) {
                PonteDiagnostics.log("quit: not ready after \(AppRules.QUIT_WAIT_MAX_MS) ms; quitting anyway")
            }
            sender.reply(toApplicationShouldTerminate: true)
        }
        return .terminateLater
    }
}
