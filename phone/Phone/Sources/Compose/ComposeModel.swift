// The phone's composes (docs/phone-app.md, "Compose"): what it sent, or holds until the network is back, until a Mac
// lists the item each filed, kept in a file in the App Group; which items' threads the owner has read; and the toast
// after a send. The rules are the codec's (`PendingCompose`, `FromYou`); this is the I/O around them.
import Foundation
import Network
import SwiftUI

/// The file: the pending composes and, per item, the newest thread entry its page showed.
private struct ComposeFile: Codable {
  var pending: [PendingCompose] = []
  var seen: [String: Date] = [:]
}

@MainActor
final class ComposeModel: ObservableObject {
  /// The one per process: the app's screens and the voice shortcut (`ComposeBosunIntent`) both send through it, so
  /// that neither writes the file over what the other kept.
  static let shared = ComposeModel()

  @Published private(set) var pending: [PendingCompose] = []
  @Published private(set) var seen: [String: Date] = [:]
  /// The line that shows for a few seconds after a send: "Sent to Home".
  @Published var toast: ComposeToast?
  /// The composes being saved in iCloud now: a flush (the network monitor's first report, a refresh) skips them while
  /// a send's own upload runs.
  private var uploading: Set<String> = []
  let demo = BosunConfig.demo
  /// The demo's replies sent this launch, which its Mac lists in their items' threads (`DemoData.withReplies`).
  private(set) var demoReplies: [Command] = []
  private let monitor = NWPathMonitor()

  private static var file: URL { GroupFiles.root.appendingPathComponent("composes.json") }
  /// The photos of the composes held here, one folder per compose, kept until it leaves the list.
  let photoFiles = ComposePhotoFiles(
    root: GroupFiles.root.appendingPathComponent("compose-photos", isDirectory: true))
  /// Composes whose photos are kept (`hold`) and whose send has not put them in the list yet: the tidy keeps them.
  private var holding: Set<String> = []

  /// The sheet, when open: a new compose, or one that replaces a compose not yet taken (Edit).
  @Published var draft: ComposeDraft?

  init() {
    if demo {
      // The demo starts the same each launch and keeps nothing.
      pending = DemoLaunch.compose ? [DemoData.pendingCompose(now: Date())] : []
      if DemoLaunch.stress { pending = pending.map(DemoData.stressed) }
    } else {
      let stored = (try? Data(contentsOf: Self.file)).flatMap {
        try? JSONLines.decoder().decode(ComposeFile.self, from: $0)
      }
      pending = stored?.pending ?? []
      seen = stored?.seen ?? [:]
    }
    // The network back: what waits for it goes now.
    monitor.pathUpdateHandler = { [weak self] path in
      guard path.status == .satisfied else { return }
      Task { @MainActor in await self?.flush() }
    }
    monitor.start(queue: DispatchQueue(label: "compose.network"))
  }

  deinit { monitor.cancel() }

  private func save() {
    photoFiles.tidy(keeping: Set(pending.map(\.id)).union(holding).union(uploading))
    guard !demo else { return }
    let file = ComposeFile(pending: pending, seen: seen)
    guard let data = try? JSONLines.encoder().encode(file) else { return }
    try? FileManager.default.createDirectory(at: GroupFiles.root, withIntermediateDirectories: true)
    try? data.write(to: Self.file, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
  }

  // MARK: Sending

  /// Keeps a compose's photos on this phone before its send (Face ID done, the sheet still open): nil when kept, else
  /// what the composer shows, and nothing is sent.
  func hold(_ photos: [Data], for id: String) -> String? {
    guard !photos.isEmpty else { return nil }
    do {
      try photoFiles.write(photos, for: id)
      holding.insert(id)
      return nil
    } catch {
      Recorder.note("compose-photos-not-kept", String(describing: error), source: Source.app)
      return "The photos couldn't be kept on this phone, so nothing was sent."
    }
  }

  /// After Face ID: kept first (a send that fails waits for the network), then saved in iCloud, then watched until its
  /// Mac lists the item when the app's screens sent it (`model`). The toast says where it went: shown in the app, or
  /// returned for Siri to say (`announce` false).
  @discardableResult
  func send(
    _ command: Command, macName: String, model: PhoneModel?, announce: Bool = true
  ) async -> ComposeToast {
    pending.insert(PendingCompose(command: command, saved: false), at: 0)
    holding.remove(command.commandId)
    save()
    let landed = demo ? markSavedInDemo(command.commandId) : await upload(command.commandId)
    let sent = ComposeToast(mac: macName, reply: command.args["item"] != nil, waiting: !landed)
    if announce { toast = sent }
    if landed, let model { watch(command.commandId, model: model) }
    return sent
  }

  /// A compose that ended without an item, sent again as a new command with the same words: the old one taken back
  /// first (cancelled if it still waits). nil when sent; else why not (its Mac took it meanwhile).
  func resend(_ id: String, macName: String, model: PhoneModel) async -> String? {
    guard let old = pending.first(where: { $0.id == id }) else { return nil }
    // Read before the cancel, which removes the old compose and so its photos.
    let photos = photoFiles.read(id)
    if let refused = await cancel(id) { return refused }
    let fresh = Command.draft(deployment: old.deployment, action: .compose, args: old.command.args)
    if let refused = hold(photos, for: fresh.commandId) { return refused }
    await send(fresh, macName: macName, model: model)
    return nil
  }

  /// Saves one held compose; `requestedAt` becomes the time of the save, as iCloud's `createdAt` will be.
  @discardableResult
  private func upload(_ id: String) async -> Bool {
    guard !uploading.contains(id), var command = pending.first(where: { $0.id == id && !$0.saved })?.command
    else { return false }
    uploading.insert(id)
    defer { uploading.remove(id) }
    command.requestedAt = Date()
    do {
      let sent = try await PhoneCloud.send(command, photos: photoFiles.files(id))
      update(id) {
        $0.command = sent
        $0.saved = true
      }
      return true
    } catch {
      Recorder.note("compose-send-held", PhoneCloud.short(error), source: Source.app)
      return false
    }
  }

  private func markSavedInDemo(_ id: String) -> Bool {
    update(id) {
      $0.saved = true
      $0.command.requestedAt = Date()
    }
    if let saved = pending.first(where: { $0.id == id }), saved.item != nil {
      demoReplies.append(saved.command)
    }
    return true
  }

  /// Every compose still held for the network, oldest first.
  func flush() async {
    let unsaved = pending.filter { !$0.saved }
    guard !demo, !unsaved.isEmpty else { return }
    Recorder.note("compose-flush", "\(unsaved.count) kept on this phone", source: Source.app)
    for compose in unsaved.reversed() { await upload(compose.id) }
  }

  // MARK: Reading back

  /// The records of the composes still on their way read again, then the list kept to what is still pending.
  func refresh(macs: [MacRecord]) async {
    await flush()
    if demo {
      let now = Date()
      pending = pending.map { compose in
        var taken = compose
        taken.command = DemoData.taken(compose.command, now: now)
        return taken
      }
    } else {
      for compose in pending where compose.saved && !CommandText.isFinal(compose.command.state) {
        await reread(compose.id)
      }
      await expireUntakenPhotos()
    }
    pending = FromYou.kept(pending, macs: macs, now: Date())
    save()
  }

  /// A compose with photos that no Mac took within its day is ended here, so that its photos leave iCloud even if its
  /// Mac never comes back (its relay would expire it the same way).
  private func expireUntakenPhotos() async {
    let now = Date()
    let stale = pending.filter {
      $0.saved && $0.command.state == .requested && PhotoRules.count($0.command.args) > 0
        && now.timeIntervalSince($0.command.requestedAt) > CommandRules.composeMaxAge
    }
    for compose in stale {
      do {
        guard let after = try await PhoneCloud.expireCommand(id: compose.id) else { continue }
        update(compose.id) { $0.command = after }
      } catch {
        Recorder.note("compose-expire-failed", PhoneCloud.short(error), source: Source.app)
      }
    }
  }

  private func reread(_ id: String) async {
    do {
      guard let fresh = try await PhoneCloud.fetchCommand(id: id) else {
        // Gone (swept, or unreadable): nothing left to follow.
        pending.removeAll { $0.id == id }
        return
      }
      update(id) { $0.command = fresh }
    } catch {
      Recorder.note("compose-read-failed", PhoneCloud.short(error), source: Source.app)
    }
  }

  /// The Macs read again a few times after a send (`AnswerWatch.delays`), as after an answer: the Mac record has no
  /// push. Ends once the compose leaves the list: its Mac lists its item, or a reply shows in its item's thread
  /// (`FromYou.landed`; ending when its record was done hid the reply until the next read, task:2026-12-08/2mr6nc).
  /// An open item page reads on its own as well (`ThreadRefresh`).
  private func watch(_ id: String, model: PhoneModel) {
    Task {
      for delay in demo ? [1, 1, 1] : AnswerWatch.delays {
        try? await Task.sleep(for: .seconds(delay))
        await model.loadMacs()
        await refresh(macs: model.macs)
        guard pending.contains(where: { $0.id == id }) else { return }
      }
    }
  }

  // MARK: Cancel, remove, read

  /// Takes a compose back: one not in iCloud yet, or one that ended, only leaves this phone; one still requested is
  /// cancelled in iCloud. nil when it is gone; else what the phone shows (the Mac took it first, or iCloud failed).
  func cancel(_ id: String) async -> String? {
    guard let compose = pending.first(where: { $0.id == id }) else { return nil }
    if !compose.saved || demo || CommandText.isFinal(compose.command.state) {
      remove(id)
      return nil
    }
    guard compose.command.state == .requested else { return Self.tooLate }
    do {
      let after = try await PhoneCloud.cancelCommand(id: id)
      if after == nil || after?.state == .cancelled {
        remove(id)
        return nil
      }
      if let after { update(id) { $0.command = after } }
      return Self.tooLate
    } catch {
      Recorder.note("compose-cancel-failed", PhoneCloud.short(error), source: Source.app)
      return CommandText.cloudDown
    }
  }

  static let tooLate = "Too late to cancel: the Mac took it."

  func remove(_ id: String) {
    pending.removeAll { $0.id == id }
    save()
  }

  /// The item's page showed its thread: its replies are read.
  func markSeen(_ item: ComposedItem) {
    guard let newest = ItemReading.newest(item), seen[item.id] != newest else { return }
    seen[item.id] = newest
    save()
  }

  /// The replies on an item still on their way (a reply is a compose with `item`), oldest first.
  func replies(on itemId: String) -> [PendingCompose] {
    pending.filter { $0.item == itemId }.sorted { $0.command.requestedAt < $1.command.requestedAt }
  }

  private func update(_ id: String, _ change: (inout PendingCompose) -> Void) {
    guard let index = pending.firstIndex(where: { $0.id == id }) else { return }
    change(&pending[index])
    save()
  }
}

/// What the sheet opens with: empty, or a compose's words to send again changed (`replacing` its id).
struct ComposeDraft: Identifiable {
  var deployment: String?
  var args: [String: String] = [:]
  var replacing: String?
  /// The photos of the compose it replaces (JPEGs as they were sent).
  var photos: [Data] = []
  let id = UUID()
}
