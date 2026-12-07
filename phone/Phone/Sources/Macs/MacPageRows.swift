// The rows a Mac's page is built of: a label and its value, a day's accessibility, and a button style that keeps a
// disabled control readable.
import SwiftUI

/// A day's accessibility: the day's name, on or off, and the id the tests use (`<prefix>-<letter>`).
struct DayAccess: ViewModifier {
  let letter: Character
  let on: Bool
  var prefix = "day"

  func body(content: Content) -> some View {
    content
      .accessibilityLabel(MacDays.fullNames[String(letter)] ?? String(letter))
      .accessibilityValue(on ? "on" : "off")
      .accessibilityIdentifier("\(prefix)-\(letter)")
  }
}

/// A label and its value: side by side, or at the accessibility sizes the label over the value, so that no
/// word or version is broken across lines.
struct ValueRow: View {
  let title: String
  let value: String
  var oneLine = false
  /// Held back (the Mac's password): a lock before the value, which stays readable.
  var locked = false
  @Environment(\.dynamicTypeSize) private var typeSize

  var body: some View {
    if typeSize.isAccessibilitySize {
      VStack(alignment: .leading, spacing: 2) {
        Text(title).foregroundStyle(Color.primary)
        valueText
      }
      .frame(maxWidth: .infinity, alignment: .leading)
    } else {
      HStack {
        Text(title).foregroundStyle(Color.primary)
        Spacer()
        valueText
      }
    }
  }

  @ViewBuilder private var valueText: some View {
    if locked {
      HStack(spacing: 4) {
        Image(systemName: "lock.fill").font(.caption).foregroundStyle(.secondary).accessibilityHidden(true)
        plainValue
      }
    } else {
      plainValue
    }
  }

  @ViewBuilder private var plainValue: some View {
    if oneLine {
      Text(value).foregroundStyle(.secondary).lineLimit(1).minimumScaleFactor(0.5)
    } else {
      Text(value).foregroundStyle(.secondary)
    }
  }
}

/// A button drawn as its label says, disabled or not: a day the Mac's password holds back in the Schedule editor keeps
/// its colours and stays readable (the system's styles grey a disabled button's fill and text alike), and why it is
/// held back is the lock and the section's footer. Dimmed only while pressed.
struct ReadableButtonStyle: ButtonStyle {
  func makeBody(configuration: Configuration) -> some View {
    configuration.label
      .contentShape(Rectangle())
      .opacity(configuration.isPressed ? 0.6 : 1)
  }
}
