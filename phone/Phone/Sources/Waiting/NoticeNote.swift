// A notice (`Notice`) on Waiting and on its page: quiet, never amber, since it asks nothing.
import SwiftUI

/// In place of the answers on a notice's card: a note, never a button.
struct NoticeNote: View {
  let askId: String

  var body: some View {
    Label(Notice.label, systemImage: "info.circle")
      .foregroundStyle(Palette.muted)
      .font(.subheadline.weight(.semibold))
      .frame(minHeight: 44, alignment: .leading)
      .accessibilityElement(children: .ignore)
      .accessibilityLabel(Notice.label)
      .accessibilityIdentifier("notice-\(askId)")
  }
}

/// In place of the answers on a notice's page: that there are none, and where the items it counts are.
struct NoticeSection: View {
  var body: some View {
    Section {
      Label(Notice.label, systemImage: "info.circle")
        .font(.headline)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Notice.label)
        .accessibilityIdentifier("request-notice")
      Text(Notice.pageLine).foregroundStyle(.secondary)
        .accessibilityIdentifier("request-notice-line")
    }
  }
}
