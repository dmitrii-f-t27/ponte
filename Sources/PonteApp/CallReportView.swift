import AppKit
import PonteSpeech
import SwiftUI

// The call analysis in the main window: the toolbar button «Отчёт по звонку» and the report window (a sheet) with
// its progress, the selectable report text and «Обновить», «Скопировать», «Сохранить в TXT». MainView adds both with
// one line: `.callAnalysis()`. Tooltips are accessibility hints (.help crashes SwiftUI on macOS 27).

extension View {
    /// The toolbar button «Отчёт по звонку» and the report sheet (CallAnalysisModel).
    func callAnalysis() -> some View { modifier(CallAnalysisHost()) }
}

private struct CallAnalysisHost: ViewModifier {
    @Environment(AppModel.self) private var model

    func body(content: Content) -> some View {
        @Bindable var analysis = model.analysis
        content
            .toolbar { CallReportToolbar() }
            // On its own view, so it never competes with the wizard and checklist sheet of MainView.
            .background {
                Color.clear
                    .sheet(isPresented: $analysis.showReport) {
                        CallReportView()
                            .environment(model)
                            .zenTheme(model.zenPalette)
                    }
            }
    }
}

private struct CallReportToolbar: ToolbarContent {
    @Environment(AppModel.self) private var model

    var body: some ToolbarContent {
        ToolbarItem(placement: .primaryAction) {
            Button {
                model.analysis.openReport(model)
            } label: {
                Label("Отчёт по звонку",
                      systemImage: model.analysis.notesFailing ? "exclamationmark.triangle" : "doc.text.magnifyingglass")
            }
            .disabled(!model.analysis.reportButtonEnabled(lines: model.lines.count))
            .accessibilityHint(model.analysis.notesFailing
                ? "Заметки ИИ во время звонка не обновляются: откройте, чтобы увидеть причину"
                : "Отчёт ИИ по звонку: важные данные, договорённости и задачи, с выгрузкой в TXT")
        }
    }
}

struct CallReportView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        let analysis = model.analysis
        let palette = model.zenPalette
        VStack(alignment: .leading, spacing: 14) {
            header(analysis, palette: palette)
            if analysis.building {
                progressRow(analysis, palette: palette)
            }
            if let error = analysis.reportError {
                warning(error, palette: palette)
            }
            if let report = analysis.report, !report.complete {
                warning("Отчёт неполный: сервис оборвал ответ, не дописав его (предел длины ответа или фильтр сервиса). "
                        + "Нажмите «Обновить» или выберите в настройках модель с большим пределом ответа.", palette: palette)
            }
            content(analysis, palette: palette)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            if let status = analysis.notesStatus, model.isRunning {
                Label(status, systemImage: "note.text")
                    .font(.caption)
                    .foregroundStyle(palette.desc)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let url = analysis.report?.savedURL {
                savedRow("Сохранено: \((url.path as NSString).abbreviatingWithTildeInPath)", url, palette: palette)
            }
            if let url = analysis.autosavedURL {
                savedRow("Отчёт прошлого звонка сохранён: \((url.path as NSString).abbreviatingWithTildeInPath)", url, palette: palette)
            }
            if let error = analysis.previousReportError {
                Label(error, systemImage: "exclamationmark.circle")
                    .font(.callout)
                    .foregroundStyle(palette.desc)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
            }
            buttons(analysis)
        }
        .padding(20)
        .frame(minWidth: 660, idealWidth: 760, minHeight: 520, idealHeight: 640)
        .background(ZenWindowBackground().ignoresSafeArea())
        .zenTheme(palette)
    }

    private func header(_ analysis: CallAnalysisModel, palette: ZenPalette) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Image(systemName: "doc.text.magnifyingglass")
                .foregroundStyle(palette.accent)
            Text("Отчёт по звонку")
                .font(.title2.weight(.semibold))
                .foregroundStyle(palette.text)
            Spacer()
            if let report = analysis.report {
                Text("\(report.service) · \(CallAnalysisModel.clock(report.madeAt))")
                    .font(.callout)
                    .foregroundStyle(palette.desc)
                    .lineLimit(1)
            }
        }
    }

    private func progressRow(_ analysis: CallAnalysisModel, palette: ZenPalette) -> some View {
        HStack(spacing: 10) {
            ProgressView().controlSize(.small)
            Text(analysis.progressText ?? "Готовлю отчёт…")
                .foregroundStyle(palette.desc)
                .fixedSize(horizontal: false, vertical: true)
            Spacer()
            if let start = analysis.buildStartedAt {
                TimelineView(.periodic(from: start, by: 1)) { context in
                    Text("\(max(0, Int(context.date.timeIntervalSince(start)))) с")
                        .monospacedDigit()
                        .foregroundStyle(palette.desc)
                }
            }
        }
        .font(.callout)
    }

    @ViewBuilder private func content(_ analysis: CallAnalysisModel, palette: ZenPalette) -> some View {
        if let report = analysis.report {
            ScrollView {
                Text(report.text)
                    .font(.body)
                    .foregroundStyle(palette.text)
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(14)
            }
            .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(palette.paneRest))
            .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).strokeBorder(palette.rim, lineWidth: 1))
        } else if analysis.building {
            placeholder("hourglass", "Отчёт составляется",
                        "Сервис читает стенограмму звонка. На длинном звонке и бесплатной модели это может занять пару минут.", palette: palette)
        } else {
            explanation(analysis, palette: palette)
        }
    }

    private func warning(_ text: String, palette: ZenPalette) -> some View {
        Label(text, systemImage: "exclamationmark.triangle.fill")
            .foregroundStyle(palette.gold)
            .fixedSize(horizontal: false, vertical: true)
            .textSelection(.enabled)
    }

    @ViewBuilder private func explanation(_ analysis: CallAnalysisModel, palette: ZenPalette) -> some View {
        switch analysis.buildCheck {
        case AnalysisRules.checkOff:
            VStack(spacing: 12) {
                placeholder("pause.circle", "Анализ звонка выключен",
                            "Переключатель «Анализировать звонок» в настройках выключен: стенограмма никуда не отправляется.", palette: palette)
                SettingsLink { Text("Открыть настройки") }
            }
        case AnalysisRules.checkNotSet:
            VStack(spacing: 12) {
                placeholder("key", "Анализ не настроен", (analysis.configProblem ?? "")
                            + " Настройки → «Анализ звонка»: сервис, модель и API-ключ.", palette: palette)
                SettingsLink { Text("Открыть настройки") }
            }
        case AnalysisRules.checkNoLines:
            placeholder("text.bubble", "Реплик пока нет", "Отчёт появится, когда в звонке будут фразы.", palette: palette)
        default:
            placeholder("doc.text", "Отчёта ещё нет", "Нажмите «Обновить», чтобы составить отчёт по звонку.", palette: palette)
        }
    }

    private func placeholder(_ icon: String, _ title: String, _ text: String, palette: ZenPalette) -> some View {
        VStack(spacing: 8) {
            Image(systemName: icon)
                .font(.largeTitle)
                .foregroundStyle(palette.muted)
            Text(title)
                .font(.headline)
                .foregroundStyle(palette.text)
            Text(text)
                .foregroundStyle(palette.desc)
                .multilineTextAlignment(.center)
                .frame(maxWidth: 460)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func savedRow(_ text: String, _ url: URL, palette: ZenPalette) -> some View {
        HStack(spacing: 8) {
            Label(text, systemImage: "checkmark.circle.fill")
                .foregroundStyle(palette.accent)
                .lineLimit(1)
                .truncationMode(.middle)
            Button("Показать") { NSWorkspace.shared.activateFileViewerSelecting([url]) }
                .buttonStyle(.link)
                .accessibilityHint("Показать файл в Finder")
        }
        .font(.callout)
    }

    private func buttons(_ analysis: CallAnalysisModel) -> some View {
        HStack(spacing: 10) {
            Button {
                analysis.buildReport()
            } label: {
                Label("Обновить", systemImage: "arrow.clockwise")
            }
            .buttonStyle(ZenActionButtonStyle())
            .disabled(analysis.buildCheck != AnalysisRules.checkOK)
            .accessibilityHint("Составить отчёт заново по всем репликам звонка")
            Button {
                analysis.copyReport()
            } label: {
                Label("Скопировать", systemImage: "doc.on.doc")
            }
            .buttonStyle(ZenGhostButtonStyle())
            .disabled(analysis.report == nil)
            .accessibilityHint("Скопировать текст отчёта")
            Button {
                analysis.saveReport()
            } label: {
                Label("Сохранить в TXT", systemImage: "square.and.arrow.down")
            }
            .buttonStyle(ZenGhostButtonStyle())
            .disabled(analysis.report == nil)
            .accessibilityHint("Сохранить отчёт и стенограмму в ~/Documents/Ponte")
            Spacer()
            Button("Закрыть") { dismiss() }
                .buttonStyle(ZenGhostButtonStyle())
                .keyboardShortcut(.cancelAction)
        }
        .controlSize(.large)
    }
}
