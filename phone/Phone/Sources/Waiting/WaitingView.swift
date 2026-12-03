// Waiting: the requests from the owner's Macs that still need an answer, a section per Mac.
import SwiftUI

enum Ages {
    /// "2 min. ago" style, abbreviated.
    static func text(_ date: Date, now: Date = Date()) -> String {
        let f = RelativeDateTimeFormatter()
        f.unitsStyle = .abbreviated
        return f.localizedString(for: date, relativeTo: now)
    }
}

enum MacName {
    /// The Mac's name for a header: the unset deployment is "This Mac".
    static func text(_ deployment: String) -> String {
        deployment == Deployment.fallback ? "This Mac" : SpokenName.deployment(deployment)
    }
}

/// Puts the Waiting count under the large title on iOS 26 and later (`.navigationSubtitle`); before that
/// the list shows it as its first row (`WaitingCountRow`), so the availability split lives only here.
struct WaitingCountSubtitle: ViewModifier {
    let text: String?

    static var isNative: Bool {
        if #available(iOS 26, *) { true } else { false }
    }

    @ViewBuilder
    func body(content: Content) -> some View {
        if #available(iOS 26, *), let text {
            content.navigationSubtitle(text)
        } else {
            content
        }
    }
}

/// The count as the list's first row, for iOS before 26.
private struct WaitingCountRow: View {
    let text: String?

    var body: some View {
        if let text, !WaitingCountSubtitle.isNative {
            Text(text).font(.footnote).foregroundStyle(.secondary)
                .listRowBackground(Color.clear)
                .accessibilityIdentifier("waiting-count")
        }
    }
}

struct WaitingView: View {
    @EnvironmentObject var model: PhoneModel
    @State private var chooseAsk: Ask?
    @State private var voiceAsk: Ask?
    @State private var path: [String] = []

    var body: some View {
        NavigationStack(path: $path) {
            Group {
                if !model.groups.isEmpty {
                    list
                } else if model.asksError != nil {
                    failed
                } else {
                    empty
                }
            }
            .navigationTitle("Waiting")
            .modifier(WaitingCountSubtitle(text: countText))
            // A refused second answer says so briefly in the default UI (the details are in Diagnostics).
            .task(id: model.notice) {
                guard model.notice != nil else { return }
                try? await Task.sleep(for: .seconds(4))
                if !Task.isCancelled { model.notice = nil }
            }
            .navigationDestination(for: String.self) { id in
                if let ask = model.asks.first(where: { $0.askId == id }) { RequestView(ask: ask) }
            }
            .refreshable { await model.loadAsks() }
            .sheet(item: $chooseAsk, onDismiss: model.recompute) { ask in
                NavigationStack { ChoiceView(ask: ask) }.environmentObject(model)
            }
            .sheet(item: $voiceAsk, onDismiss: model.recompute) { ask in
                NavigationStack { VoiceAnswerView(ask: ask) }
            }
            .onChange(of: model.waiting) { _, waiting in openFirstIfAsked(waiting) }
        }
    }

    private var countText: String? {
        WaitingCount.text(requests: model.waiting.count, macs: model.groups.count)
    }

    private var empty: some View {
        ContentUnavailableView {
            Label("Nothing waiting", systemImage: "tray")
        } description: {
            VStack(spacing: 4) {
                if let notice = model.notice { Text(notice).accessibilityIdentifier("waiting-notice") }
                if let last = lastAnswered {
                    Text("Last answered \(Ages.text(last))")
                }
            }
        }
    }

    /// The requests could not be read and none are on screen: the plain sentence, never "Nothing waiting"
    /// (which would be a false all-clear). The error itself is in Diagnostics.
    private var failed: some View {
        ContentUnavailableView {
            Label("Waiting", systemImage: "icloud.slash")
        } description: {
            Text(CommandText.cloudDown)
        } actions: {
            Button("Try again") { Task { await model.loadAsks() } }
        }
        .accessibilityIdentifier("waiting-error")
    }

    private var lastAnswered: Date? {
        model.history.first { entry in
            if case .answered = entry.outcome { return true }
            return false
        }?.at
    }

    private var list: some View {
        List {
            WaitingCountRow(text: countText)
            if let notice = model.notice {
                Text(notice).font(.footnote).foregroundStyle(.secondary).accessibilityIdentifier("waiting-notice")
            }
            if model.asksError != nil {
                // The list is from the last good read: some requests may be missing.
                Text(CommandText.cloudDown).font(.footnote).foregroundStyle(.secondary)
                    .accessibilityIdentifier("waiting-error")
            }
            ForEach(model.groups, id: \.deployment) { group in
                Section {
                    ForEach(group.asks, id: \.askId) { ask in row(ask) }
                } header: {
                    header(group.deployment, count: group.asks.count)
                }
            }
        }
    }

    /// The Mac's name leading and its request count trailing, read as one phrase ("home, 8 requests").
    private func header(_ deployment: String, count: Int) -> some View {
        let name = MacName.text(deployment)
        return HStack {
            Text(name)
            Spacer()
            Text("\(count)").monospacedDigit().accessibilityIdentifier("mac-count-\(deployment)")
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(name), \(count) request\(count == 1 ? "" : "s")")
    }

    private func row(_ ask: Ask) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(SpokenName.words(ask.window).isEmpty ? "bosun" : SpokenName.words(ask.window))
                    .font(.subheadline.weight(.semibold))
                Spacer()
                Text(Ages.text(ask.sentAt)).font(.caption).foregroundStyle(.secondary)
            }
            Text(ask.title).font(.body).accessibilityIdentifier("title-\(ask.askId)")
            AnswerButtons(
                ask: ask,
                onAnswer: { text, via in Task { await model.answer(ask, text: text, via: via) } },
                onChoose: { chooseAsk = ask },
                onVoice: { voiceAsk = ask })
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("row-\(ask.askId)")
        .contentShape(Rectangle())
        .onTapGesture { path.append(ask.askId) }
        .swipeActions(edge: .trailing) {
            Button("Dismiss", role: .destructive) { model.dismiss(ask) }
        }
    }

    /// DEBUG only: `-bosunOpen first` (or an ask id) opens that request's page at launch, for screenshots.
    private func openFirstIfAsked(_ waiting: [Ask]) {
        #if DEBUG
        guard path.isEmpty, let target = Self.launchOpen else { return }
        let ask = target == "first" ? model.groups.first?.asks.first : waiting.first { $0.askId == target }
        if let ask { path = [ask.askId] }
        #endif
    }

    #if DEBUG
    static var launchOpen: String? {
        let args = ProcessInfo.processInfo.arguments
        guard let i = args.firstIndex(of: "-bosunOpen"), i + 1 < args.count else { return nil }
        return args[i + 1]
    }
    #endif
}
