// An item the phone sent, as its Mac lists it (docs/phone-app.md, "Compose"): where it stands, what it started (with
// links), the short thread with the orchestrator, and a reply box. A reply is a note on the item, never an approval:
// anything that waits on you comes as a Needs-you card.
import SwiftUI

struct ComposedItemView: View {
  @EnvironmentObject var model: PhoneModel
  @EnvironmentObject var compose: ComposeModel
  let deployment: String
  let itemId: String

  private var item: ComposedItem? {
    FromYou.mac(deployment, in: model.macs)?.status.items.first { $0.id == itemId }
  }

  var body: some View {
    Group {
      if let item {
        page(item)
      } else {
        ContentUnavailableView(
          "Not listed any more", systemImage: "tray",
          description: Text("\(MacName.text(deployment, macs: model.macs)) no longer lists \(itemId)."))
      }
    }
    .background(Palette.ground)
    .modifier(ThreadRefresh(deployment: deployment, itemId: itemId))
    .navigationTitle("From you")
    .navigationBarTitleDisplayMode(.inline)
  }

  private func page(_ item: ComposedItem) -> some View {
    ScrollView {
      VStack(alignment: .leading, spacing: 22) {
        ComposedItemHeader(item: item, macName: MacName.text(deployment, macs: model.macs))
        if !item.children.isEmpty { ComposedChildren(children: item.children) }
        ComposedThread(item: item, replies: compose.replies(on: item.id), macs: model.macs)
      }
      .padding(.horizontal, 20).padding(.top, 8).padding(.bottom, 24)
    }
    .safeAreaInset(edge: .bottom) {
      if item.open { ComposeReplyBox(deployment: deployment, itemId: item.id) }
    }
    // The thread shown is the thread read: its replies stop counting as unread.
    .onAppear { compose.markSeen(item) }
    .onChange(of: ItemReading.newest(item)) { _, _ in compose.markSeen(item) }
  }
}

/// The pill, the title, the words sent, and the progress line.
struct ComposedItemHeader: View {
  @EnvironmentObject var compose: ComposeModel
  let item: ComposedItem
  let macName: String

  var body: some View {
    VStack(alignment: .leading, spacing: 10) {
      let pill = FromYouPill.itemPill(ItemReading.of(item, seen: compose.seen[item.id]))
      HStack(spacing: 8) {
        Text(pill.words).font(.caption.weight(.semibold)).foregroundStyle(pill.text)
          .padding(.horizontal, 9).padding(.vertical, 3).background(Capsule().fill(pill.ground))
          .accessibilityIdentifier("item-pill")
        Text(verbatim: item.id).font(.caption).foregroundStyle(Palette.muted).textSelection(.enabled)
      }
      Text(item.shownTitle).font(.title3.weight(.semibold)).foregroundStyle(Palette.ink)
      if !item.text.isEmpty, item.text != item.shownTitle {
        Text(item.text).font(.body).foregroundStyle(Palette.inkSoft)
      }
      progress
    }
  }

  private var progress: some View {
    VStack(alignment: .leading, spacing: 4) {
      Text(stateLine).font(.subheadline.weight(.semibold)).foregroundStyle(Palette.ink)
      if let summary = item.summary {
        Text(summary).font(.subheadline).foregroundStyle(Palette.inkSoft).accessibilityIdentifier(
          "item-summary")
      }
    }
    .padding(14)
    .frame(maxWidth: .infinity, alignment: .leading)
    .background(RoundedRectangle(cornerRadius: 14).fill(Palette.section))
  }

  /// "Home · accepted · with api · filed 25 min ago".
  private var stateLine: String {
    var parts = [macName, item.state.isEmpty ? "filed" : item.state]
    if let window = item.workingIn, item.open { parts.append("with \(WindowLabel.text(window))") }
    if let since = item.since { parts.append("filed \(Ages.text(since))") }
    return parts.joined(separator: " \u{00B7} ")
  }
}

/// What it started: each child with its state, a link when it has one, amber when it waits on you.
struct ComposedChildren: View {
  let children: [ComposedChild]

  var body: some View {
    VStack(alignment: .leading, spacing: 8) {
      Text("What it started").font(BosunType.captionHeading).foregroundStyle(Palette.inkSoft)
      VStack(spacing: 0) {
        ForEach(Array(children.enumerated()), id: \.offset) { index, child in
          if index > 0 { Palette.line.frame(height: 1).padding(.leading, 14) }
          row(child)
        }
      }
      .background(RoundedRectangle(cornerRadius: 14).fill(Palette.section))
    }
  }

  @ViewBuilder private func row(_ child: ComposedChild) -> some View {
    let label = HStack(spacing: 10) {
      VStack(alignment: .leading, spacing: 2) {
        Text(child.title.isEmpty ? child.id : child.title).foregroundStyle(Palette.ink)
        Text(
          ([child.kind, child.state] + (child.needsYou ? ["waits on you"] : [])).filter { !$0.isEmpty }
            .joined(separator: " \u{00B7} ")
        )
        .font(.footnote).foregroundStyle(child.needsYou ? Palette.amberText : Palette.muted)
      }
      .frame(maxWidth: .infinity, alignment: .leading)
      if child.url != nil {
        Image(systemName: "arrow.up.right").font(.footnote).foregroundStyle(Palette.muted)
          .accessibilityHidden(true)
      }
    }
    .padding(.horizontal, 14).padding(.vertical, 10)
    .overlay(alignment: .leading) {
      if child.needsYou { Palette.amber.frame(width: 3).padding(.vertical, 8) }
    }
    if let url = child.url {
      Link(destination: url) { label }.accessibilityIdentifier("item-child-\(child.id)")
    } else {
      label.accessibilityElement(children: .combine).accessibilityIdentifier("item-child-\(child.id)")
    }
  }
}

/// The thread: the orchestrator's lines on the left, yours on the right, and replies still on their way under them.
struct ComposedThread: View {
  let item: ComposedItem
  let replies: [PendingCompose]
  let macs: [MacRecord]

  var body: some View {
    VStack(alignment: .leading, spacing: 8) {
      Text("Thread").font(BosunType.captionHeading).foregroundStyle(Palette.inkSoft)
      if item.thread.isEmpty, replies.isEmpty {
        Text("Nothing yet. bosun writes here when it has news; anything that needs you comes as a card.")
          .font(.footnote).foregroundStyle(Palette.muted)
      }
      ForEach(Array(item.thread.enumerated()), id: \.offset) { _, entry in
        bubble(entry.text, mine: entry.from == .you, note: Ages.text(entry.at))
          .accessibilityIdentifier(entry.from == .you ? "thread-you" : "thread-bosun")
      }
      ForEach(replies) { reply in
        let mac = FromYou.mac(reply.deployment, in: macs)
        bubble(
          reply.text, mine: true,
          note: reply.words(mac: mac, macName: MacName.text(reply.deployment, macs: macs), now: Date())
        )
        .opacity(0.6)
        .accessibilityIdentifier("thread-on-its-way")
      }
    }
  }

  private func bubble(_ text: String, mine: Bool, note: String) -> some View {
    VStack(alignment: mine ? .trailing : .leading, spacing: 3) {
      Text(text).font(.body).foregroundStyle(Palette.ink)
        .padding(.horizontal, 14).padding(.vertical, 10)
        .background(RoundedRectangle(cornerRadius: 16).fill(mine ? Palette.tealSoft : Palette.section))
      Text(mine ? "You \u{00B7} \(note)" : "bosun \u{00B7} \(note)").font(.caption2).foregroundStyle(
        Palette.muted)
    }
    .frame(maxWidth: .infinity, alignment: mine ? .trailing : .leading)
    .padding(mine ? .leading : .trailing, 40)
    .accessibilityElement(children: .combine)
  }
}
