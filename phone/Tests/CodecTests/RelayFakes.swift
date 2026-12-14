// Fakes of the relay engine's ports: a clock that moves only when told, a state file in memory that keeps
// every save, a bosun that replies from the sample report and records each call, and a record store.
import Foundation
import Synchronization
import XCTest

@testable import BosunCodec

enum RelayFixture {
  static let start = Date(timeIntervalSince1970: 1_796_380_000)  // 2026-12-04, after the sample's asks

  static func reportData() throws -> Data {
    let url = try XCTUnwrap(Bundle.module.url(forResource: "Fixtures/phone-report", withExtension: "json"))
    return try Data(contentsOf: url)
  }

  static func report() throws -> RelayReport { try RelayReport.decode(reportData()) }

  /// The sample report without the asks whose ids are given.
  static func reportData(dropping ids: Set<String>) throws -> Data {
    var root = try XCTUnwrap(try JSONSerialization.jsonObject(with: reportData()) as? [String: Any])
    let asks = try XCTUnwrap(root["asks"] as? [[String: Any]])
    root["asks"] = asks.filter { !ids.contains(($0["id"] as? String) ?? "") }
    return try JSONSerialization.data(withJSONObject: root)
  }

  /// The sample report with its `mac` object edited: set or remove keys.
  static func reportData(editingMac edit: (inout [String: Any]) -> Void) throws -> Data {
    var root = try XCTUnwrap(try JSONSerialization.jsonObject(with: reportData()) as? [String: Any])
    var mac = try XCTUnwrap(root["mac"] as? [String: Any])
    edit(&mac)
    root["mac"] = mac
    return try JSONSerialization.data(withJSONObject: root)
  }

  /// The sample report with each ask edited.
  static func reportDataEditingAsks(_ edit: (inout [String: Any]) -> Void) throws -> Data {
    var root = try XCTUnwrap(try JSONSerialization.jsonObject(with: reportData()) as? [String: Any])
    var asks = try XCTUnwrap(root["asks"] as? [[String: Any]])
    for index in asks.indices { edit(&asks[index]) }
    root["asks"] = asks
    return try JSONSerialization.data(withJSONObject: root)
  }

  static func ok(_ stdout: Data = Data()) -> RunResult {
    RunResult(exit: 0, stdout: stdout, lastErrorLine: "")
  }
}

final class FakeClock: RelayClock {
  private let date: Mutex<Date>

  init(_ start: Date = RelayFixture.start) { date = Mutex(start) }

  func now() -> Date { date.withLock { $0 } }

  func advance(_ seconds: TimeInterval) { date.withLock { $0 += seconds } }
}

struct DiskFull: Error {}

final class FakeStates: StateStore {
  private struct Box {
    var current: RelayState
    var saved: [RelayState] = []
    var failing = false
  }

  private let box: Mutex<Box>

  init(_ initial: RelayState = RelayState()) { box = Mutex(Box(current: initial)) }

  func load() -> RelayState { box.withLock { $0.current } }

  func save(_ state: RelayState) throws {
    try box.withLock {
      if $0.failing { throw DiskFull() }
      $0.current = state
      $0.saved.append(state)
    }
  }

  /// Every save throws while set.
  func failing(_ fails: Bool) { box.withLock { $0.failing = fails } }

  var saved: [RelayState] { box.withLock { $0.saved } }
  var current: RelayState { box.withLock { $0.current } }
}

struct BosunCall: Equatable, Sendable {
  var args: [String]
  var input: String?
  var timeout: TimeInterval
  /// The state file's content when the call was made.
  var stateAtRun: RelayState?
}

final class FakeBosun: BosunRunner {
  private struct Box {
    var replies: [String: RunResult] = [:]
    var calls: [BosunCall] = []
    var detached: [[String]] = []
    var detachedStarts = true
  }

  private let box = Mutex(Box())
  private let states: FakeStates?

  init(states: FakeStates? = nil) { self.states = states }

  /// Replies to every call whose args start with the words of `key` ("phone report", "refresh").
  func reply(_ key: String, _ result: RunResult) { box.withLock { $0.replies[key] = result } }

  func detachedStarts(_ starts: Bool) { box.withLock { $0.detachedStarts = starts } }

  var calls: [BosunCall] { box.withLock { $0.calls } }
  var detached: [[String]] { box.withLock { $0.detached } }

  /// The calls whose args start with the words of `key` ("phone answer", "send").
  func calls(_ key: String) -> [BosunCall] { calls.filter { Self.matches($0.args, key) } }

  func run(_ args: [String], input: String?, timeout: TimeInterval) async -> RunResult {
    let state = states?.current
    return box.withLock {
      $0.calls.append(BosunCall(args: args, input: input, timeout: timeout, stateAtRun: state))
      if let reply = $0.replies.first(where: { Self.matches(args, $0.key) })?.value { return reply }
      let report = Self.matches(args, "phone report") ? (try? RelayFixture.reportData()) : nil
      return RelayFixture.ok(report ?? Data())
    }
  }

  func startDetached(_ args: [String]) -> Bool {
    box.withLock {
      $0.detached.append(args)
      return $0.detachedStarts
    }
  }

  private static func matches(_ args: [String], _ key: String) -> Bool {
    args.starts(with: key.split(separator: " ").map(String.init))
  }
}

struct MacSave: Equatable, Sendable {
  var deployment: String
  var status: Data
  var at: Date
}

struct Sweep: Equatable, Sendable {
  var olderThan: Date
  var limit: Int
}

actor FakeStore: RecordStore {
  var asks: [String: Ask] = [:]
  var macSaves: [MacSave] = []
  var closesSaves: [MacCloses] = []
  var answerQueries: [[String]] = []
  var answersToReturn: [SeenAnswer] = []
  var commandQueries: [String] = []
  var commands: [(Command, createdAt: Date)] = []
  var claimWins = true
  /// The claim lands, then its reply is lost with this error (a timeout, a dropped connection).
  var claimReplyLost: StoreError?
  var claimed: [String] = []
  var finished: [Command] = []
  var events: [Event] = []
  var sweeps: [Sweep] = []
  /// Every call, by name, in order.
  var calls: [String] = []
  /// A failure for every call of the name, until cleared.
  var failures: [String: StoreError] = [:]
  /// A failure for every call of any name (the network gone), until cleared.
  var failingAll: StoreError?

  func fail(_ call: String, _ error: StoreError?) { failures[call] = error }
  func failAll(_ error: StoreError?) { failingAll = error }
  func setAnswers(_ seen: [SeenAnswer]) { answersToReturn = seen }
  func setCommands(_ list: [(Command, createdAt: Date)]) { commands = list }
  func setClaimWins(_ wins: Bool) { claimWins = wins }
  func loseClaimReply(_ error: StoreError?) { claimReplyLost = error }
  func preload(_ ask: Ask) { asks[ask.askId] = ask }
  /// The photos a command's record holds, by command id: what `fetchPhotos` writes into the folder.
  var photos: [String: [Data]] = [:]
  /// Each fetch of photos: the command id and the folder it was given.
  var photoFetches: [(String, URL)] = []
  func setPhotos(_ id: String, _ bodies: [Data]) { photos[id] = bodies }

  private func enter(_ call: String) throws(StoreError) {
    calls.append(call)
    if let error = failures[call] ?? failingAll { throw error }
  }

  func saveNewAsk(_ ask: Ask) async throws(StoreError) {
    try enter("saveNewAsk")
    guard asks[ask.askId] == nil else { throw .exists }
    asks[ask.askId] = ask
  }

  func saveMac(deployment: String, status: Data, at: Date) async throws(StoreError) {
    try enter("saveMac")
    macSaves.append(MacSave(deployment: deployment, status: status, at: at))
  }

  func saveCloses(_ closes: MacCloses) async throws(StoreError) {
    try enter("saveCloses")
    closesSaves.append(closes)
  }

  func answers(askIds: [String]) async throws(StoreError) -> [SeenAnswer] {
    try enter("answers")
    answerQueries.append(askIds)
    return answersToReturn.filter { askIds.contains($0.answer.askId) }
  }

  func requestedCommands(deployment: String) async throws(StoreError) -> [(Command, createdAt: Date)] {
    try enter("requestedCommands")
    commandQueries.append(deployment)
    // Not filtered by state, as iCloud's query is: the engine must ignore what isn't requested itself, and a claimed
    // command stays listed here until its finish, as a slow index would keep it.
    return commands.filter { $0.0.deployment == deployment }
  }

  func claim(_ command: Command) async throws(StoreError) -> Bool {
    try enter("claim")
    guard claimWins else { return false }
    claimed.append(command.commandId)
    if let claimReplyLost { throw claimReplyLost }
    return true
  }

  func finish(_ command: Command) async throws(StoreError) {
    try enter("finish")
    finished.append(command)
    commands.removeAll { $0.0.commandId == command.commandId }
  }

  func fetchPhotos(_ command: Command, into folder: URL) async throws(StoreError) -> Int {
    try enter("fetchPhotos")
    photoFetches.append((command.commandId, folder))
    let bodies = photos[command.commandId] ?? []
    for (index, body) in bodies.enumerated() {
      let file = folder.appendingPathComponent("\(index + 1).jpg")
      guard (try? body.write(to: file)) != nil else { throw .other("can't write a photo") }
    }
    return bodies.count
  }

  func saveEvent(_ event: Event) async throws(StoreError) {
    try enter("saveEvent")
    events.append(event)
  }

  func sweep(olderThan: Date, limit: Int) async throws(StoreError) -> Int {
    try enter("sweep")
    sweeps.append(Sweep(olderThan: olderThan, limit: limit))
    return 0
  }
}

/// An inbox in a temporary folder of its own, which records the folders it made and removed.
final class FakeInbox: PhotoInbox, @unchecked Sendable {
  private let lock = NSLock()
  let root = FileManager.default.temporaryDirectory.appendingPathComponent(
    "relay-inbox-\(UUID().uuidString)", isDirectory: true)
  private var madeFolders: [URL] = []
  private var removedFolders: [URL] = []
  var failing = false
  var made: [URL] { lock.withLock { madeFolders } }
  var removed: [URL] { lock.withLock { removedFolders } }

  func folder(for commandId: String) throws -> URL {
    if failing { throw PhotoProblem(reason: "disk full") }
    let folder = try FolderPhotoInbox(root: root).folder(for: commandId)
    lock.withLock { madeFolders.append(folder) }
    return folder
  }

  func remove(_ folder: URL) {
    FolderPhotoInbox(root: root).remove(folder)
    lock.withLock { removedFolders.append(folder) }
  }
}

/// The relay's log lines, kept.
final class FakeLog: RelayLog, @unchecked Sendable {
  private let lock = NSLock()
  private var kept: [String] = []
  var lines: [String] { lock.withLock { kept } }
  func line(_ text: String) { lock.withLock { kept.append(text) } }
}

/// The engine with its fakes, as every test builds it.
struct RelayRig {
  let clock: FakeClock
  let states: FakeStates
  let bosun: FakeBosun
  let store: FakeStore
  let log = FakeLog()
  let inbox: FakeInbox
  let engine: RelayEngine

  init(
    state: RelayState = RelayState(), store: FakeStore = FakeStore(), clock: FakeClock = FakeClock(),
    inbox: FakeInbox = FakeInbox()
  ) {
    self.clock = clock
    self.inbox = inbox
    states = FakeStates(state)
    bosun = FakeBosun(states: states)
    self.store = store
    engine = RelayEngine(
      store: store, bosun: bosun, clock: clock, states: states, deploymentFallback: "acme-fallback",
      build: "20261204.1200", inbox: inbox, log: log)
  }

  /// A rig on the same store and clock, starting from this one's saved state: the relay restarted.
  func restarted() -> RelayRig { RelayRig(state: states.current, store: store, clock: clock, inbox: inbox) }
}

extension RelayFixture {
  /// A requested command for acme-laptop, created `age` seconds before the start.
  static func command(
    _ action: CommandAction, _ args: [String: String] = [:], id: String = "1796380000-a1b2c3",
    age: TimeInterval = 60
  ) -> (Command, createdAt: Date) {
    let requested = start.addingTimeInterval(-age)
    let command = Command(
      commandId: id, deployment: "acme-laptop", action: action, args: args, requestedAt: requested)
    return (command, requested)
  }
}
