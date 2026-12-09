// What `bosun phone report --json` prints, as the relay reads it: the Mac's record, the open asks as
// records, and the folders to watch. The contract is `"contract": 1` and only grows, so keys this build
// does not know are ignored, and the unknown parts of `mac.status` are kept when the Mac record is saved.
import Foundation

struct ReportMac: Sendable {
  /// The identifier fixed at setup (`BOSUN_DEPLOYMENT`); nil from a bosun that sends none.
  var id: String?
  /// The display name (`BOSUN_MAC_NAME`); also the id's stand-in when there is no `id`.
  var name: String
  /// The phone's `MacStatus` JSON object, as bytes, so that fields this build does not know survive.
  var status: Data

  /// What every record of this Mac is keyed by: the id, cleaned as the phone cleans it, so that renaming a Mac
  /// never splits its records; the name when the id is missing, blank or unreadable.
  var deployment: String {
    let fixed = (id ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    return Deployment.clean(fixed.isEmpty ? name : fixed)
  }
}

struct ReportAsk: Decodable, Equatable, Sendable {
  enum Kind: String, Decodable, Sendable { case permission, question, dialog, proposal, command }

  var id: String
  var window: String
  var title: String
  var body: String
  var effect: String
  var category: String
  /// An unknown kind reads as `.dialog`: the phone then only says to go to the Mac.
  var kind: Kind
  var options: [String]
  var yes: String?
  var no: String?
  var recommended: Int?
  var takesText: Bool
  var variant: Variant
  var since: Date
  var held: Bool
  /// When a held ask's hold ends on its cap (bosun's 2 minutes for an ask the phone can answer); nil for an ask
  /// held with no cap (at the Mac, while the Mac is in use), for one not held, and from a bosun that sends none.
  var heldUntil: Date?
  /// A proposal's line under the title (`Subtitle`); "" for every other ask.
  var subtitle: String
  /// A `command` ask's whole command (`CommandAsk`); "" for every other ask.
  var command: String
  var answerable: Bool

  private enum Keys: String, CodingKey {
    case id, window, kind, title, body, options, yes, no, recommended, takesText, effect, category
    case variant, since, held, heldUntil, subtitle, answerable, command
  }

  init(from decoder: any Decoder) throws {
    let fields = try decoder.container(keyedBy: Keys.self)
    id = try fields.decode(String.self, forKey: .id)
    window = try fields.decode(String.self, forKey: .window)
    kind = Kind(rawValue: try fields.decodeIfPresent(String.self, forKey: .kind) ?? "") ?? .dialog
    title = try fields.decodeIfPresent(String.self, forKey: .title) ?? ""
    body = try fields.decodeIfPresent(String.self, forKey: .body) ?? ""
    options = try fields.decodeIfPresent([String].self, forKey: .options) ?? []
    yes = try fields.decodeIfPresent(String.self, forKey: .yes)
    no = try fields.decodeIfPresent(String.self, forKey: .no)
    recommended = try fields.decodeIfPresent(Int.self, forKey: .recommended)
    takesText = try fields.decodeIfPresent(Bool.self, forKey: .takesText) ?? false
    effect = Effect.clean(try fields.decodeIfPresent(String.self, forKey: .effect))
    let given = try fields.decodeIfPresent(String.self, forKey: .category)
    answerable = try fields.decodeIfPresent(Bool.self, forKey: .answerable) ?? false
    command = try fields.decodeIfPresent(String.self, forKey: .command) ?? ""
    category = Self.category(
      given, kind: kind, answerable: answerable, options: options, recommended: recommended)
    subtitle = Subtitle.clean(try fields.decodeIfPresent(String.self, forKey: .subtitle))
    variant = Variant(lenient: try fields.decodeIfPresent(String.self, forKey: .variant))
    let text = try fields.decode(String.self, forKey: .since)
    guard let date = ISO.parse(text) else {
      throw DecodingError.dataCorruptedError(
        forKey: .since, in: fields, debugDescription: "not an ISO 8601 date: \(text)")
    }
    since = date
    held = try fields.decodeIfPresent(Bool.self, forKey: .held) ?? false
    let holdEnd = (try? fields.decodeIfPresent(String.self, forKey: .heldUntil)) ?? nil
    heldUntil = Self.holdEnd(keyed: fields.contains(.heldUntil), holdEnd, held: held, since: date)
  }

  /// A report with no `heldUntil` key comes from a bosun that capped every hold at 2 minutes, so its held ask's
  /// hold ends then; otherwise the time given, nil for a null or a time that doesn't parse (a hold with no cap).
  static func holdEnd(keyed: Bool, _ text: String?, held: Bool, since: Date) -> Date? {
    guard held else { return nil }
    guard keyed else { return since.addingTimeInterval(legacyHoldCap) }
    return text.flatMap(ISO.parse)
  }

  /// bosun's hold before `heldUntil`: every held ask was sent after at most this long.
  static let legacyHoldCap: TimeInterval = 120

  /// Only the Mac can answer it: the phone shows no actions, and the relay refuses any answer to it.
  var atMac: Bool { category == AskCategory.atMac }

  /// A long command the phone may show whole and answer from the request's view (`CommandAsk`): bosun marked it
  /// answerable and sent a command of at most `CommandAsk.limit` characters. Its category stays at the Mac.
  var answerableCommand: Bool {
    kind == .command && answerable && !command.isEmpty && command.count <= CommandAsk.limit
  }

  /// Fails closed: a dialog, or a question with fewer than two options kept, is at the Mac whatever it carried; a
  /// proposal is too, unless bosun marked it answerable with the Face ID approval's category (step 2).
  /// A category bosun gave is kept (read leniently); a missing one comes from the kind.
  static func category(
    _ given: String?, kind: Kind, answerable: Bool, options: [String], recommended: Int?
  ) -> String {
    let kept = Choice.options(options)
    if kind == .dialog || kind == .command || (kind == .question && kept.isEmpty) { return AskCategory.atMac }
    if kind == .proposal {
      return answerable && given == AskCategory.decideAuth ? AskCategory.decideAuth : AskCategory.atMac
    }
    if let given { return AskCategory.lenient(given) }
    if kind == .permission { return AskCategory.decideAuth }
    return Choice.category(options: kept, recommended: recommended) ?? AskCategory.atMac
  }

  /// The Ask record for iCloud. An ask at the Mac has no actions, whatever it carried.
  func record(deployment: String) -> Ask {
    let kept = atMac ? [] : Choice.options(options)
    return Ask(
      askId: id, title: title, body: body, variant: variant, window: WindowName.clean(window),
      category: category, sentAt: since, deployment: deployment, options: kept,
      recommended: Choice.recommended(recommended, options: kept), effect: effect, subtitle: subtitle,
      command: answerableCommand ? command : "")
  }
}

private struct ReportJSONMac: Decodable {
  var id: String?
  var name: String

  private enum Keys: String, CodingKey { case id, name }

  /// An `id` that is missing or not a string reads as none: the name then stands in for it.
  init(from decoder: any Decoder) throws {
    let fields = try decoder.container(keyedBy: Keys.self)
    id = fields.lenient(String.self, .id)
    name = try fields.decode(String.self, forKey: .name)
  }
}

/// `decode(_:)` is the entry point; the type is not `Decodable`, because `mac.status` is kept as raw bytes.
struct RelayReport: Sendable {
  var contract: Int
  var mac: ReportMac
  var asks: [ReportAsk]
  var watch: [String]

  private struct Typed: Decodable {
    var contract: Int
    var mac: ReportJSONMac
    var asks: [ReportAsk]
    var watch: [String]?
  }

  static func decode(_ data: Data) throws -> RelayReport {
    let typed = try JSONDecoder().decode(Typed.self, from: data)
    return RelayReport(
      contract: typed.contract,
      mac: ReportMac(id: typed.mac.id, name: typed.mac.name, status: try statusBytes(in: data)),
      asks: typed.asks, watch: typed.watch ?? [])
  }

  private static func statusBytes(in data: Data) throws -> Data {
    let root = try JSONSerialization.jsonObject(with: data) as? [String: Any]
    let mac = root?["mac"] as? [String: Any]
    guard let status = mac?["status"] as? [String: Any] else {
      throw DecodingError.dataCorrupted(
        .init(codingPath: [], debugDescription: "mac.status is not a JSON object"))
    }
    return try JSONSerialization.data(withJSONObject: status, options: [.sortedKeys])
  }
}

/// The relay's changes to a Mac status it did not write: its list of closed asks, the phone answers that missed
/// (`RelayAsks.missed`), the command actions it knows (`actions`, which the phone checks before it offers one
/// that an older relay would refuse), and that it fetches a compose's photos (`composePhotos`).
enum MacStatusPatch {
  static let actions = CommandAction.allCases.map(\.rawValue)
  /// This relay fetches a compose's photos and passes them to bosun (`MacStatus.takesPhotos`).
  static let composePhotos = 1

  static func patched(_ status: Data, closed: [String], missed: [String: String]) throws -> Data {
    guard var object = try JSONSerialization.jsonObject(with: status) as? [String: Any] else {
      throw DecodingError.dataCorrupted(
        .init(codingPath: [], debugDescription: "the status is not a JSON object"))
    }
    object["closed"] = closed
    object["missed"] = missed
    object["actions"] = actions
    object["composePhotos"] = composePhotos
    return try JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])
  }
}
