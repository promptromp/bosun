// History: what happened to each request, newest first, a section per day.
import SwiftUI

enum HistoryText {
  /// The pill: `<answer> · <via label>`, "dismissed", "closed on <Mac>" or "expired"; a notice's own words
  /// (`Notice.outcome`).
  static func pill(_ entry: HistoryEntry, macs: [MacRecord]) -> String {
    if let words = Notice.outcome(entry.askId, entry.outcome) { return words }
    switch entry.outcome {
    case .answered(let text, let via): return "\(text) · \(ViaLabel.text(via))"
    case .dismissed: return "dismissed"
    case .closedOnMac(let deployment): return "closed on \(MacName.text(deployment, macs: macs))"
    case .expired: return "expired"
    case .ended: return "not answered here"
    }
  }

  static func sender(_ entry: HistoryEntry, macs: [MacRecord]) -> String {
    let window = SpokenName.words(entry.window).isEmpty ? "bosun" : SpokenName.words(entry.window)
    return "\(MacName.text(entry.deployment, macs: macs)) · \(window)"
  }
}

struct OutcomePill: View {
  let entry: HistoryEntry
  let macs: [MacRecord]
  /// Names the pill in the layout checks' report: the request's id.
  let auditId: String

  var body: some View {
    let answered = entry.outcome.isAnswered
    let words = HistoryText.pill(entry, macs: macs)
    Pill(
      words: words, text: answered ? Color.accentColor : Color.secondary,
      ground: answered ? Color.accentColor.opacity(0.15) : Color.secondary.opacity(0.15),
      auditId: "history-pill-\(auditId)", font: .caption.weight(.medium))
  }
}

struct HistoryView: View {
  @EnvironmentObject var model: PhoneModel

  var body: some View {
    NavigationStack {
      Group {
        if model.history.isEmpty, model.historyAtEnd {
          ContentUnavailableView("No answers yet", systemImage: "clock.arrow.circlepath")
        } else {
          list
        }
      }
      // Every state on bosun's ground, the empty and error screens too (the system's empty view has none).
      .bosunGround()
      .navigationTitle("History")
      .appHeader()
      .composeButton()
      // History's own source: what is new among the older requests (and the first page of them, the first time).
      .task { await model.refreshHistory() }
      .refreshable { await model.refreshHistory() }
      .navigationDestination(for: HistoryEntry.self) { entry in
        ReadOnlyRequestView(
          entry: entry, ask: model.asks.first { $0.askId == entry.askId }, macs: model.macs)
      }
    }
  }

  private var list: some View {
    let missed = MacRows.missedMap(model.macs)
    let settled = MacRows.settledMap(model.macs)
    return BosunList {
      ForEach(HistoryRule.byDay(model.history, calendar: .current), id: \.day) { section in
        Section(DayHeader.text(section.day)) {
          ForEach(section.entries, id: \.askId) { entry in
            NavigationLink(value: entry) {
              row(
                entry, missed: AnswerMiss.historyLine(entry, missed: missed),
                unsent: AnswerUnsent.historyLine(entry, unsent: model.unsentAnswers),
                settled: SettledText.historyLine(entry, settled: settled, now: Date()))
            }
            .accessibilityIdentifier("history-\(entry.askId)")
          }
        }
      }
      if !model.historyAtEnd { older }
    }
  }

  /// One more stretch of older requests, read from iCloud a page at a time (a year at most).
  private var older: some View {
    Section {
      Button {
        Task { await model.loadOlderHistory() }
      } label: {
        HStack {
          Text("Show older").fontWeight(.semibold).foregroundStyle(Palette.action)
          Spacer()
          if model.historyLoading { ProgressView() }
        }
      }
      .disabled(model.historyLoading)
      .accessibilityIdentifier("history-older")
    }
  }

  /// `missed`: why the answer never reached its window, while its Mac says so. `unsent`: that the answer is still on
  /// this phone, not sent yet. `settled`: what settled a request handled elsewhere, while its Mac says.
  private func row(_ entry: HistoryEntry, missed: String?, unsent: String?, settled: String?) -> some View {
    VStack(alignment: .leading, spacing: 6) {
      // The time sits under the sender: beside it, it wrapped mid-word at the large text sizes.
      Text(HistoryText.sender(entry, macs: model.macs)).font(.subheadline.weight(.semibold))
      Text(entry.at, style: .time).font(.caption).foregroundStyle(.secondary)
      Text(entry.title).font(.body)
      OutcomePill(entry: entry, macs: model.macs, auditId: entry.askId).accessibilityIdentifier(
        "pill-\(entry.askId)")
      if let missed {
        Label(missed, systemImage: "exclamationmark.triangle")
          .font(.footnote).foregroundStyle(.orange)
          .accessibilityIdentifier("missed-\(entry.askId)")
      }
      if let unsent {
        Label(unsent, systemImage: "icloud.slash")
          .font(.footnote).foregroundStyle(Palette.amberText)
          .accessibilityIdentifier("unsent-\(entry.askId)")
      }
      if let settled {
        Label(settled, systemImage: "checkmark.circle")
          .font(.footnote).foregroundStyle(.secondary)
          .accessibilityIdentifier("settled-\(entry.askId)")
      }
    }
  }
}

extension HistoryEntry: Hashable {
  func hash(into hasher: inout Hasher) { hasher.combine(askId) }
}

/// A finished request: its text when the ask is still known, and how it ended. No way to answer.
struct ReadOnlyRequestView: View {
  let entry: HistoryEntry
  let ask: Ask?
  let macs: [MacRecord]

  var body: some View {
    BosunForm {
      Section {
        Text("\(HistoryText.sender(entry, macs: macs)) · \(Ages.text(ask?.sentAt ?? entry.at))")
          .font(.subheadline).foregroundStyle(.secondary)
        Text(entry.title).font(.headline)
        // Its text from History's own store once the request is past Waiting's fetch.
        if let body = ask?.body ?? entry.body, !body.isEmpty {
          Text(body).accessibilityIdentifier("page-body")
        }
      }
      Section("Outcome") {
        OutcomePill(entry: entry, macs: macs, auditId: "page-\(entry.askId)")
          .accessibilityIdentifier("page-pill")
        if case .answered(let text, let via) = entry.outcome {
          LabeledContent("Answer", value: text)
          LabeledContent("Sent from", value: ViaLabel.text(via))
        }
        LabeledContent("When", value: entry.at.formatted(date: .abbreviated, time: .shortened))
      }
    }
    .navigationTitle("Request")
    .navigationBarTitleDisplayMode(.inline)
  }
}
