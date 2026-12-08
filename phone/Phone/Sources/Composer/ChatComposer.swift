// The chat composer (docs/design/phone-composer.md): one field anchored at the bottom of the item thread and of the
// compose sheet, growing to several lines inside a rounded rectangle (never a capsule, whose ends cut the text), with
// + on the left (photos from the library or the camera), the mic on the right (dictation) and Send. Two looks while
// the owner chooses (`ComposerLook`): a card with its tools on a row under the text, or one row. The rules of when
// Send is on and when the count shows are `ComposerRules`; the host owns the text, the photos and what Send does.
import SwiftUI

/// A photo waiting in the composer, shown as a thumbnail with a remove button.
struct ComposerAttachment: Identifiable, Equatable {
  let id: String
  let image: UIImage
}

/// Where + takes a photo from. Files come later.
enum ComposerSource: CaseIterable {
  case library, camera
}

/// What the composer's buttons do; the host decides.
struct ComposerActions {
  var attach: (ComposerSource) -> Void = { _ in }
  var remove: (String) -> Void = { _ in }
  var mic: () -> Void = {}
  var send: () -> Void = {}
}

struct ChatComposer: View {
  let look: ComposerLook
  let placeholder: String
  @Binding var text: String
  var attachments: [ComposerAttachment] = []
  /// The Mac takes photos: + shows only then.
  var canAttach = true
  var listening = false
  var sendEnabled = false
  /// What VoiceOver says for Send ("Send the reply", "Send with Face ID").
  var sendLabel = "Send"
  var count: String?
  /// The line under the field: a refusal (in red) or a note.
  var note: String?
  var noteIsProblem = false
  /// The accessibility identifiers' prefix: `<prefix>-text`, `-send`, `-mic`, `-attach`, `-note`.
  var identifier = "composer"
  var actions = ComposerActions()

  @ScaledMetric(relativeTo: .body) private var scaledButton: CGFloat = 36
  /// A button's side: grows with the text, up to a size that leaves the field its width.
  private var button: CGFloat { min(max(scaledButton, 36), 52) }

  var body: some View {
    VStack(alignment: .leading, spacing: 6) {
      switch look {
      case .card: card
      case .row: row
      }
      if let note {
        Text(note).font(.caption).foregroundStyle(noteIsProblem ? Palette.problem : Palette.muted)
          .accessibilityIdentifier("\(identifier)-note")
      }
    }
  }

  // MARK: The two looks

  private var card: some View {
    VStack(alignment: .leading, spacing: 0) {
      if !attachments.isEmpty { thumbnails.padding([.horizontal, .top], 10) }
      field.padding(.horizontal, 14).padding(.top, 12).padding(.bottom, 4)
      HStack(spacing: 8) {
        if canAttach { plus(filled: true) }
        Spacer(minLength: 0)
        if let count { countText(count) }
        mic(inside: false)
        send
      }
      .padding(.horizontal, 8).padding(.bottom, 8)
    }
    .background(box)
  }

  private var row: some View {
    HStack(alignment: .bottom, spacing: 8) {
      if canAttach { plus(filled: true) }
      VStack(alignment: .leading, spacing: 8) {
        if !attachments.isEmpty { thumbnails }
        HStack(alignment: .bottom, spacing: 6) {
          field.padding(.vertical, 8)
          mic(inside: true)
        }
      }
      .padding(.leading, 14).padding(.trailing, 4).padding(.vertical, 2)
      .background(box)
      send
    }
    .overlay(alignment: .topTrailing) { if let count { countText(count).offset(y: -18) } }
  }

  /// A rounded rectangle, not a capsule: several lines keep clear of its corners.
  private var box: some View {
    RoundedRectangle(cornerRadius: 20, style: .continuous).fill(Palette.section)
      .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous).stroke(Palette.line))
  }

  // MARK: The parts

  private var field: some View {
    TextField(placeholder, text: $text, axis: .vertical)
      .font(.body).foregroundStyle(Palette.ink)
      .lineLimit(1...8)
      .frame(minHeight: button - 8)
      .accessibilityIdentifier("\(identifier)-text")
  }

  private var thumbnails: some View {
    ScrollView(.horizontal, showsIndicators: false) {
      HStack(spacing: 8) {
        ForEach(attachments) { photo in thumbnail(photo) }
      }
    }
  }

  private func thumbnail(_ photo: ComposerAttachment) -> some View {
    Image(uiImage: photo.image).resizable().scaledToFill()
      .frame(width: 64, height: 64)
      .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
      .overlay(alignment: .topTrailing) {
        Button {
          actions.remove(photo.id)
        } label: {
          Image(systemName: "xmark.circle.fill").font(.title3).symbolRenderingMode(.palette)
            .foregroundStyle(.white, .black.opacity(0.6))
        }
        .buttonStyle(.plain).padding(3)
        .accessibilityLabel("Remove the photo")
      }
      .accessibilityLabel("Photo")
  }

  private func plus(filled: Bool) -> some View {
    Menu {
      Button {
        actions.attach(.library)
      } label: {
        Label("Photo Library", systemImage: "photo.on.rectangle")
      }
      Button {
        actions.attach(.camera)
      } label: {
        Label("Camera", systemImage: "camera")
      }
    } label: {
      Image(systemName: "plus").font(.body.weight(.semibold)).foregroundStyle(Palette.ink)
        .frame(width: button, height: button)
        .background(Circle().fill(filled ? Palette.fill : .clear))
    }
    .accessibilityLabel("Add a photo")
    .accessibilityIdentifier("\(identifier)-attach")
  }

  private func mic(inside: Bool) -> some View {
    Button(action: actions.mic) {
      Image(systemName: listening ? "stop.fill" : "mic")
        .font(.body.weight(.semibold))
        .foregroundStyle(listening ? Palette.onTeal : Palette.ink)
        .frame(width: button, height: button)
        .background(Circle().fill(listening ? Palette.teal : (inside ? .clear : Palette.fill)))
    }
    .buttonStyle(.plain)
    .accessibilityLabel(listening ? "Stop dictating" : "Dictate")
    .accessibilityIdentifier("\(identifier)-mic")
  }

  private var send: some View {
    Button(action: actions.send) {
      Image(systemName: "arrow.up").font(.body.weight(.bold)).foregroundStyle(Palette.onAction)
        .frame(width: button, height: button)
        .background(Circle().fill(Palette.action.opacity(sendEnabled ? 1 : 0.3)))
    }
    .buttonStyle(.plain)
    .disabled(!sendEnabled)
    .accessibilityLabel(sendLabel)
    .accessibilityIdentifier("\(identifier)-send")
  }

  private func countText(_ count: String) -> some View {
    Text(verbatim: count).font(.caption).monospacedDigit().foregroundStyle(Palette.muted)
      .accessibilityIdentifier("\(identifier)-count")
  }
}
