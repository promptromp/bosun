// The chat composer (docs/design/phone-composer.md): one card anchored at the bottom of the item thread and of the
// compose sheet. The field takes the card's whole width and grows to several lines inside a rounded rectangle (never
// a capsule, whose ends cut the text); under it a row of tools: the count when the text nears its limit, the mic
// (dictation) and Send. The owner chose the card (decision:task:2026-12-08/kpgg7q/szqyv0); + (photos from the library
// or the camera, task:2026-12-08/1amcsr) takes the tool row's left end when the Mac takes photos, and the photos wait
// as thumbnails above the text. The rules of when Send is on, when the count shows and how big a thumbnail's remove
// button is are `ComposerRules`; the host owns the text, the photos, the dictation and what Send does.
import SwiftUI

struct ChatComposer: View {
  let placeholder: String
  @Binding var text: String
  var listening = false
  var sendEnabled = false
  /// Something is on its way: the field takes no typing until it is.
  var busy = false
  /// What VoiceOver says for Send ("Send the reply", "Send with Face ID").
  var sendLabel = "Send"
  var count: String?
  /// The line under the card: a refusal (in red) or a note; none when nil or empty.
  var note: String?
  var noteIsProblem = false
  /// The photos waiting to go, as thumbnails above the text.
  var photos: [ComposerPhoto] = []
  /// + shows (the Mac takes photos), on while there is room for another.
  var canAttach = false
  var attachRoom = true
  /// The accessibility identifiers' prefix: `<prefix>-text`, `-send`, `-mic`, `-note`, `-count`, `-attach`,
  /// `-photo-<n>`, `-photo-<n>-remove`.
  var identifier = "composer"
  var mic: () -> Void = {}
  var send: () -> Void = {}
  var attach: (ComposerSource) -> Void = { _ in }
  var removePhoto: (UUID) -> Void = { _ in }

  @Environment(\.dynamicTypeSize) private var typeSize
  @ScaledMetric(relativeTo: .body) private var scaledButton: CGFloat = 36
  /// A button's side: grows with the text, up to a size that leaves the row its room.
  private var button: CGFloat { min(max(scaledButton, 36), 52) }
  @ScaledMetric(relativeTo: .body) private var scaledThumbnail: CGFloat = 64
  @ScaledMetric(relativeTo: .body) private var scaledRemove: CGFloat = 22
  private var thumbnail: CGFloat { CGFloat(ComposerRules.thumbnailSide(scaled: Double(scaledThumbnail))) }
  private var remove: CGFloat {
    CGFloat(ComposerRules.removeSide(thumbnail: Double(thumbnail), scaled: Double(scaledRemove)))
  }

  /// The lines the field grows to before it scrolls inside itself. At the accessibility sizes a line holds a word or
  /// two and eight of them filled an iPhone SE's screen, so the card stays short enough to leave the thread, or the
  /// sheet's To, in sight above it (`ComposerRules.lines`).
  private var lines: Int {
    ComposerRules.lines(accessibility: typeSize.isAccessibilitySize, largest: typeSize >= .accessibility3)
  }

  var body: some View {
    VStack(alignment: .leading, spacing: 6) {
      card
      if let note, !note.isEmpty {
        Text(note).font(.caption).foregroundStyle(noteIsProblem ? Palette.problem : Palette.muted)
          .accessibilityIdentifier("\(identifier)-note")
      }
    }
    // Always its whole height, the field's line cap being what bounds it. Offered a height, a stack shares it out:
    // where the note under the card wraps to three lines (the iPad's narrow column at the largest text size) it is
    // the more flexible of the two, so the card was offered half of what was left, the field gave way and its second
    // line was cut by the tool row (task:2026-12-08/yfqvb4). The bottom inset holding the composer offers its ideal
    // height back as a finite one, so this happened on every pass.
    .fixedSize(horizontal: false, vertical: true)
  }

  private var card: some View {
    VStack(alignment: .leading, spacing: 0) {
      if !photos.isEmpty { thumbnails.padding(.horizontal, 10).padding(.top, 10) }
      field.padding(.horizontal, 14).padding(.top, 12).padding(.bottom, 4)
      HStack(spacing: 8) {
        if canAttach { plus }
        Spacer(minLength: 0)
        if let count { countText(count) }
        micButton
        sendButton
      }
      .padding(.horizontal, 8).padding(.bottom, 8)
    }
    .background(
      RoundedRectangle(cornerRadius: 20, style: .continuous).fill(Palette.section)
        .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous).stroke(Palette.line))
    )
  }

  private var field: some View {
    TextField(placeholder, text: $text, axis: .vertical)
      .font(.body).foregroundStyle(Palette.ink)
      .lineLimit(1...lines)
      .frame(minHeight: button - 8)
      .disabled(busy)
      .accessibilityIdentifier("\(identifier)-text")
  }

  private var micButton: some View {
    Button(action: mic) {
      Image(systemName: listening ? "stop.fill" : "mic")
        .font(.body.weight(.semibold))
        .foregroundStyle(listening ? Palette.onTeal : Palette.ink)
        .frame(width: button, height: button)
        .background(Circle().fill(listening ? Palette.teal : Palette.fill))
    }
    .buttonStyle(.plain)
    .disabled(busy)
    .accessibilityLabel(listening ? "Stop dictating" : "Dictate")
    .accessibilityIdentifier("\(identifier)-mic")
  }

  private var sendButton: some View {
    Button(action: send) {
      Image(systemName: "arrow.up").font(.body.weight(.bold)).foregroundStyle(Palette.onAction)
        .frame(width: button, height: button)
        .background(Circle().fill(Palette.action.opacity(sendEnabled ? 1 : 0.3)))
    }
    .buttonStyle(.plain)
    .disabled(!sendEnabled)
    .accessibilityLabel(sendLabel)
    .accessibilityIdentifier("\(identifier)-send")
  }

  /// A horizontal scroll view takes any height it is offered, which squeezed the field to one line under the tools
  /// at the largest text size: the row is held to the thumbnails' height.
  private var thumbnails: some View {
    ScrollView(.horizontal, showsIndicators: false) {
      HStack(spacing: 8) {
        ForEach(Array(photos.enumerated()), id: \.element.id) { index, photo in
          thumbnail(photo, number: index + 1)
        }
      }
    }
    .frame(height: thumbnail)
  }

  /// The photo with its remove button in the corner: the button stays a third of the photo at most, whatever the
  /// text size (`ComposerRules.removeSide`), and its tap area reaches past the glyph.
  private func thumbnail(_ photo: ComposerPhoto, number: Int) -> some View {
    Image(uiImage: photo.image).resizable().scaledToFill()
      .frame(width: thumbnail, height: thumbnail)
      .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
      .accessibilityLabel("Photo \(number) of \(photos.count)")
      .accessibilityIdentifier("\(identifier)-photo-\(number)")
      .overlay(alignment: .topTrailing) {
        Button {
          removePhoto(photo.id)
        } label: {
          Image(systemName: "xmark.circle.fill").resizable().scaledToFit()
            .symbolRenderingMode(.palette).foregroundStyle(.white, .black.opacity(0.6))
            .frame(width: remove, height: remove)
            .padding(4)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(busy)
        .accessibilityLabel("Remove photo \(number)")
        .accessibilityIdentifier("\(identifier)-photo-\(number)-remove")
      }
  }

  private var plus: some View {
    Menu {
      Button {
        attach(.library)
      } label: {
        Label("Photo Library", systemImage: "photo.on.rectangle")
      }
      if CameraPicker.available {
        Button {
          attach(.camera)
        } label: {
          Label("Camera", systemImage: "camera")
        }
      }
    } label: {
      Image(systemName: "plus").font(.body.weight(.semibold)).foregroundStyle(Palette.ink)
        .frame(width: button, height: button)
        .background(Circle().fill(Palette.fill))
    }
    .disabled(busy || !attachRoom)
    .accessibilityLabel(attachRoom ? "Add a photo" : "Four photos is the most")
    .accessibilityIdentifier("\(identifier)-attach")
  }

  private func countText(_ count: String) -> some View {
    // One line at every size, shrunk to the room the buttons leave: "1,701 /" over "2,000" read as two numbers.
    Text(verbatim: count).font(.caption).monospacedDigit().foregroundStyle(Palette.muted)
      .lineLimit(1).minimumScaleFactor(0.5)
      .accessibilityIdentifier("\(identifier)-count")
  }
}
