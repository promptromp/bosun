// Macs: one row per Mac name seen in a report or a request; a row opens that Mac's page.
import SwiftUI

struct MacsView: View {
  @EnvironmentObject var model: PhoneModel
  @State private var path: [String] = []
  @State private var forgetting: String?

  private var rows: [MacRow] { model.macRows() }

  var body: some View {
    NavigationStack(path: $path) {
      Group {
        if !rows.isEmpty {
          list
        } else if let error = model.macsError {
          failed(error)
        } else {
          empty
        }
      }
      // Every state on bosun's ground, the empty and error screens too (the system's empty view has none).
      .bosunGround()
      .navigationTitle("Macs")
      .appHeader()
      .composeButton()
      .navigationDestination(for: String.self) { MacPageView(deployment: $0) }
      .refreshable { await model.loadMacs() }
      .onChange(of: model.macs) { _, _ in openIfAsked() }
      .onAppear { openIfAsked() }
    }
  }

  private var empty: some View {
    ContentUnavailableView {
      Label("Your Macs", systemImage: "desktopcomputer")
    } description: {
      Text(MacRows.empty)
    }
    .accessibilityIdentifier("macs-empty")
  }

  /// A failed read with nothing to show: the plain sentence, not the "no Mac yet" instructions.
  private func failed(_ sentence: String) -> some View {
    ContentUnavailableView {
      Label("Your Macs", systemImage: "icloud.slash")
    } description: {
      Text(sentence)
    } actions: {
      Button("Try again") { Task { await model.loadMacs() } }
    }
    .accessibilityIdentifier("macs-error")
  }

  private var list: some View {
    BosunList {
      if let error = model.macsError {
        Text(error).font(.footnote).foregroundStyle(.secondary).accessibilityIdentifier("macs-error")
      }
      ForEach(rows, id: \.deployment) { row in
        NavigationLink(value: row.deployment) { rowView(row) }
          .accessibilityIdentifier("mac-\(row.deployment)")
          .swipeActions(edge: .trailing, allowsFullSwipe: false) {
            Button(MacForget.action) { forgetting = row.deployment }
              .tint(.red)
              .accessibilityIdentifier("forget-\(row.deployment)")
          }
      }
    }
    .forgetConfirmation($forgetting)
  }

  private func rowView(_ row: MacRow) -> some View {
    VStack(alignment: .leading, spacing: 4) {
      HStack(spacing: 8) {
        Image(systemName: "circle.fill")
          .font(.caption)
          .foregroundStyle(row.fresh ? Color.green : Color.gray)
          .accessibilityLabel(row.fresh ? "Reported recently" : "Not reported recently")
        Text(MacName.text(row.deployment, macs: model.macs)).font(.headline)
      }
      Text(MacRows.detail(lastRequestAge: row.lastRequest.map { Ages.text($0) }, waiting: row.waiting))
        .font(.subheadline).foregroundStyle(.secondary)
      if !row.windows.isEmpty {
        Text(row.windows.map { SpokenName.words($0) }.joined(separator: ", "))
          .font(.caption).foregroundStyle(.secondary)
      }
    }
    .accessibilityElement(children: .combine)
  }

  /// DEBUG only: `-bosunOpenMac <name>` opens that Mac's page at launch, for screenshots.
  private func openIfAsked() {
    #if DEBUG
      guard path.isEmpty, let name = Self.launchOpen,
        rows.contains(where: { $0.deployment == name })
      else { return }
      path = [name]
    #endif
  }

  #if DEBUG
    static var launchOpen: String? {
      let args = ProcessInfo.processInfo.arguments
      guard let index = args.firstIndex(of: "-bosunOpenMac"), index + 1 < args.count else { return nil }
      return Deployment.clean(args[index + 1])
    }
  #endif
}
