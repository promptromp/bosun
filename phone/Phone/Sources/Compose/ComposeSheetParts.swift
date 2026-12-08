// The compose sheet's rows (split off to keep each view short): To, the hint chips, and the optional details.
import SwiftUI

/// To: the Mac, with how fresh its last report is; a menu when more than one Mac takes compose, else a label.
struct ComposeToRow: View {
  let mac: MacRecord
  let targets: [MacRecord]
  let macs: [MacRecord]
  @Binding var deployment: String

  private var fresh: Bool { MacFreshness.fresh(reportedAt: mac.reportedAt, now: Date()) }

  @Environment(\.dynamicTypeSize) private var typeSize

  private var name: String { MacName.text(mac.deployment, macs: macs) }

  /// One row while the Mac's whole name and its report's age fit; else the age goes under the chip; at the
  /// accessibility text sizes, "To" goes above it too, so the name has the whole width. The name keeps to one line, cut
  /// in the middle (the end of a computer name, "Pro M2", tells two Macs apart more often than its start), so the chip
  /// stays its height whatever the name and the text size.
  var body: some View {
    if typeSize.isAccessibilitySize {
      VStack(alignment: .leading, spacing: 4) {
        toLabel
        picker
        reported
      }
    } else {
      rows
    }
  }

  private var rows: some View {
    ViewThatFits(in: .horizontal) {
      HStack(spacing: 8) {
        toLabel
        picker
        reported
        Spacer(minLength: 0)
      }
      VStack(alignment: .leading, spacing: 4) {
        HStack(spacing: 8) {
          toLabel
          picker
        }
        reported
      }
    }
  }

  private var toLabel: some View {
    Text("To").font(.subheadline).foregroundStyle(Palette.muted).fixedSize()
  }

  @ViewBuilder private var picker: some View {
    if targets.count > 1 {
      Menu {
        Picker("To", selection: $deployment) {
          ForEach(targets, id: \.deployment) {
            Text(MacName.text($0.deployment, macs: macs)).tag($0.deployment)
          }
        }
      } label: {
        chip(menu: true)
      }
      .accessibilityLabel("To \(name)")
      .accessibilityIdentifier("compose-to")
    } else {
      chip(menu: false)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("To \(name)")
        .accessibilityIdentifier("compose-to")
    }
  }

  private var reported: some View {
    Text("reported \(Ages.text(mac.reportedAt))").font(.footnote)
      .foregroundStyle(fresh ? Palette.tealText : Palette.amberText)
      .lineLimit(1)
  }

  private func chip(menu: Bool) -> some View {
    HStack(spacing: 6) {
      Circle().fill(fresh ? Palette.teal : Palette.amber).frame(width: 8, height: 8).accessibilityHidden(true)
      // Decorative: left out at the accessibility sizes, where the name needs its width.
      if !typeSize.isAccessibilitySize {
        Image(systemName: "desktopcomputer").font(.footnote).accessibilityHidden(true)
      }
      // Cut in the middle (inside `oneLineControl`'s tail, which it would otherwise take), and capped at the first
      // accessibility size: at the largest, a small iPhone held seven characters of a name.
      Text(name).font(.subheadline.weight(.semibold))
        .truncationMode(.middle)
        .oneLineControl("compose-to-\(mac.deployment)", text: name, font: .subheadline.weight(.semibold))
        .dynamicTypeSize(...DynamicTypeSize.accessibility1)
      if menu { Image(systemName: "chevron.up.chevron.down").font(.caption2).accessibilityHidden(true) }
    }
    .foregroundStyle(Palette.ink)
    .padding(.horizontal, 12).frame(minHeight: 32)
    .background(Capsule().fill(Palette.fill))
  }
}

/// "What is it?": bosun decides, or a hint the orchestrator reads with the words (it may file it otherwise).
struct ComposeHintChips: View {
  @Binding var hint: ComposeHint?

  var body: some View {
    VStack(alignment: .leading, spacing: 8) {
      Text("What is it?").font(.subheadline.weight(.semibold)).foregroundStyle(Palette.inkSoft)
      ScrollView(.horizontal, showsIndicators: false) {
        HStack(spacing: 8) {
          chip(nil)
          ForEach(ComposeHint.allCases, id: \.self) { chip($0) }
        }
      }
      Text(Self.explanation(hint)).font(.footnote).foregroundStyle(Palette.muted)
        .accessibilityIdentifier("compose-hint-note")
    }
  }

  private func chip(_ choice: ComposeHint?) -> some View {
    let on = hint == choice
    return Button {
      hint = choice
    } label: {
      HStack(spacing: 6) {
        Image(systemName: Self.symbol(choice)).font(.footnote).accessibilityHidden(true)
        Text(choice?.label ?? "bosun decides").font(.subheadline.weight(.semibold))
      }
      .foregroundStyle(on ? Palette.onAction : Palette.ink)
      .padding(.horizontal, 12).frame(minHeight: 34)
      .background(Capsule().fill(on ? Palette.action : Palette.fill))
    }
    .buttonStyle(.plain)
    .accessibilityAddTraits(on ? .isSelected : [])
    .accessibilityIdentifier("compose-hint-\(choice?.rawValue ?? "none")")
  }

  static func symbol(_ hint: ComposeHint?) -> String {
    switch hint {
    case nil: "wand.and.stars"
    case .task: "hammer"
    case .question: "questionmark.bubble"
    case .reachOut: "paperplane"
    case .note: "note.text"
    }
  }

  static func explanation(_ hint: ComposeHint?) -> String {
    switch hint {
    case nil: "The orchestrator works out what it is; pick one only to say what you mean."
    case .task: "A task: bosun files it and hands it to a window."
    case .question: "A question: bosun answers it in the item's thread."
    case .reachOut: "Reach out: bosun drafts the message, and it waits on your Approve before it goes."
    case .note: "A note: bosun files it where it belongs."
    }
  }
}

/// Details, optional: the project (from the Mac's list) and the window (the windows it reported); bosun picks
/// when none is chosen.
struct ComposeDetails: View {
  let status: MacStatus
  @Binding var project: String?
  @Binding var window: String?

  var body: some View {
    if !status.projects.isEmpty || !status.windows.isEmpty {
      VStack(alignment: .leading, spacing: 8) {
        Text("Details \u{00B7} optional").font(.subheadline.weight(.semibold)).foregroundStyle(
          Palette.inkSoft)
        VStack(spacing: 0) {
          if !status.projects.isEmpty {
            row(
              "Project", symbol: "folder", choices: status.projects, selection: $project,
              id: "compose-project")
          }
          if !status.projects.isEmpty, !status.windows.isEmpty {
            Palette.line.frame(height: 1).padding(.leading, 44)
          }
          if !status.windows.isEmpty {
            row(
              "Window", symbol: "macwindow", choices: status.windows, selection: $window, id: "compose-window"
            )
          }
        }
        .background(RoundedRectangle(cornerRadius: 14).fill(Palette.section))
      }
    }
  }

  private func row(
    _ title: String, symbol: String, choices: [String], selection: Binding<String?>, id: String
  ) -> some View {
    Menu {
      Picker(title, selection: selection) {
        Text("bosun picks").tag(String?.none)
        ForEach(choices, id: \.self) { Text($0).tag(String?.some($0)) }
      }
    } label: {
      HStack(spacing: 12) {
        Image(systemName: symbol).frame(width: 20).foregroundStyle(Palette.muted).accessibilityHidden(true)
        Text(title).foregroundStyle(Palette.ink)
        Spacer()
        Text(selection.wrappedValue ?? "bosun picks")
          .foregroundStyle(selection.wrappedValue == nil ? Palette.muted : Palette.ink)
        Image(systemName: "chevron.up.chevron.down").font(.caption).foregroundStyle(Palette.muted)
          .accessibilityHidden(true)
      }
      .padding(.horizontal, 12).frame(minHeight: 48)
      .contentShape(Rectangle())
    }
    .accessibilityIdentifier(id)
  }
}
