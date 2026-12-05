// Waiting: the requests from the owner's Macs that still need an answer, as a to-do list of cards.
import SwiftUI

enum Ages {
  /// "2 min. ago" style, abbreviated.
  static func text(_ date: Date, now: Date = Date()) -> String {
    let formatter = RelativeDateTimeFormatter()
    formatter.unitsStyle = .abbreviated
    return formatter.localizedString(for: date, relativeTo: now)
  }

  /// "4 minutes ago", in full, for what VoiceOver reads.
  static func spoken(_ date: Date, now: Date = Date()) -> String {
    let formatter = RelativeDateTimeFormatter()
    formatter.unitsStyle = .full
    return formatter.localizedString(for: date, relativeTo: now)
  }
}

enum MacName {
  /// The Mac's name for a header: the display name its status carries, else a guess from the id (the unset
  /// deployment is "This Mac"). `macs` is what the model holds.
  static func text(_ deployment: String, macs: [MacRecord]) -> String {
    MacTitle.text(deployment: deployment, macs: macs)
  }
}

/// Puts the Waiting count under the large title on iOS 26 and later (`.navigationSubtitle`); before that, and at
/// the accessibility sizes (where the subtitle is cut short), the list shows it as its first row
/// (`WaitingCountRow`), so the availability and size split lives only here.
struct WaitingCountSubtitle: ViewModifier {
  let text: String?
  @Environment(\.dynamicTypeSize) private var typeSize

  static func isNative(accessibilitySize: Bool) -> Bool {
    if #available(iOS 26, *) { !accessibilitySize } else { false }
  }

  @ViewBuilder
  func body(content: Content) -> some View {
    if #available(iOS 26, *), let text, Self.isNative(accessibilitySize: typeSize.isAccessibilitySize) {
      content.navigationSubtitle(text)
    } else {
      content
    }
  }
}

struct WaitingView: View {
  @EnvironmentObject var model: PhoneModel
  @ObservedObject private var router = AppRouter.shared
  @State private var chooseAsk: Ask?
  @State private var voiceAsk: Ask?
  @State private var path = NavigationPath()
  @State private var unfolded = false
  @State private var snoozedShown = false

  /// Cards, snoozed requests or working windows to show; else the error, else "Nothing waiting".
  private var showsList: Bool {
    !model.waiting.isEmpty || !model.snoozed.isEmpty || !model.working.rows.isEmpty
  }

  var body: some View {
    NavigationStack(path: $path) {
      Group {
        if showsList {
          WaitingList(
            unfolded: $unfolded, headline: headline,
            onOpen: { path.append($0.askId) }, onChoose: { chooseAsk = $0 }, onVoice: { voiceAsk = $0 },
            onShowSnoozed: { snoozedShown = true },
            onOpenMac: { path.append(MacPageRoute(deployment: $0)) })
        } else if model.asksError != nil {
          failed
        } else {
          empty
        }
      }
      // Every state on bosun's ground, the empty and error screens too (the system's empty view has none).
      .bosunGround()
      .navigationTitle("Waiting")
      .appHeader()
      .modifier(WaitingCountSubtitle(text: showsList ? headline : nil))
      // A refused second answer says so briefly in the default UI (the details are in Diagnostics).
      .task(id: model.notice) {
        guard model.notice != nil else { return }
        try? await Task.sleep(for: .seconds(4))
        if !Task.isCancelled { model.notice = nil }
      }
      // A snooze that ends while the app is open brings its request back at once.
      .task(id: nextSnoozeEnd) {
        guard let end = nextSnoozeEnd else { return }
        // Looped, since a sleep may end a little early; the half second is the clock's slack.
        while !Task.isCancelled, Date() <= end {
          try? await Task.sleep(for: .seconds(max(end.timeIntervalSinceNow, 0) + 0.5))
        }
        if !Task.isCancelled { model.recompute() }
      }
      .navigationDestination(for: String.self) { id in
        if let ask = request(id) { RequestView(ask: ask) }
      }
      .navigationDestination(for: MacPageRoute.self) { MacPageView(deployment: $0.deployment) }
      .refreshable {
        async let macs: Void = model.loadMacs()
        await model.loadAsks()
        await macs
      }
      .sheet(item: $chooseAsk, onDismiss: model.recompute) { ask in
        NavigationStack { ChoiceView(ask: ask) }.environmentObject(model)
      }
      .sheet(item: $voiceAsk, onDismiss: model.recompute) { ask in
        NavigationStack { VoiceAnswerView(ask: ask) }
      }
      .sheet(isPresented: $snoozedShown) { SnoozedView().environmentObject(model) }
      .onChange(of: model.waiting) { _, waiting in
        openFirstIfAsked(waiting)
        openReview()
      }
      .onChange(of: router.reviewAskId, initial: true) { _, _ in openReview() }
    }
  }

  /// "4 need you · 2 working": the working count only when a Mac reports activity.
  private var headline: String {
    WaitingCount.headline(
      needYou: model.waiting.count, working: model.working.reported ? model.working.working : nil,
      snoozed: model.snoozed.count, failed: model.asksError != nil)
  }

  /// When the earliest snooze ends: the list is worked out again then (no polling).
  private var nextSnoozeEnd: Date? { model.snoozes.map(\.until).min() }

  /// The request a page opens: Waiting's own copy first, since a request whose answer missed carries the miss there.
  /// The Lock Screen card's long command: its page, on top of Waiting, once the request is loaded (on a cold start
  /// the link comes before the list does, and a page with no request would be blank).
  private func openReview() {
    guard let id = router.reviewAskId, request(id) != nil else { return }
    router.reviewAskId = nil
    path = NavigationPath([id])
  }

  private func request(_ id: String) -> Ask? {
    model.waiting.first { $0.askId == id } ?? model.asks.first { $0.askId == id }
  }

  private var empty: some View {
    ContentUnavailableView {
      Label("Nothing waiting", systemImage: "tray")
    } description: {
      VStack(spacing: 4) {
        if let notice = model.notice { Text(notice).accessibilityIdentifier("waiting-notice") }
        if let last = model.lastAnswered {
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

  /// DEBUG only: `-bosunOpen first` (or an ask id) opens that request's page at launch, for screenshots.
  private func openFirstIfAsked(_ waiting: [Ask]) {
    #if DEBUG
      guard path.isEmpty, let target = Self.launchOpen else { return }
      let ask = target == "first" ? model.waiting.first : waiting.first { $0.askId == target }
      if let ask { path.append(ask.askId) }
    #endif
  }

  #if DEBUG
    static var launchOpen: String? {
      let args = ProcessInfo.processInfo.arguments
      guard let index = args.firstIndex(of: "-bosunOpen"), index + 1 < args.count else { return nil }
      return args[index + 1]
    }
  #endif
}

extension PhoneModel {
  /// When the newest request answered on this phone was answered, for "Last answered".
  var lastAnswered: Date? {
    history.first { entry in
      if case .answered = entry.outcome { return true }
      return false
    }?.at
  }
}
