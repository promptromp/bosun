// Siri messaging: tests whether Siri's "Reply" to an announced communication
// notification reaches a third-party app's INSendMessageIntent handler. Swift 5 mode.
import Intents

final class IntentHandler: INExtension, INSendMessageIntentHandling {
  override func handler(for intent: INIntent) -> Any {
    Recorder.note("siri-handler", "intent=\(type(of: intent))", source: Source.intents)
    return self
  }

  /// Lenient: whoever Siri names (the notification's sender on a Reply) is accepted;
  /// with nobody named, the message goes to bosun.
  func resolveRecipients(
    for intent: INSendMessageIntent,
    with completion: @escaping ([INSendMessageRecipientResolutionResult]) -> Void
  ) {
    Recorder.note("siri-resolve-recipients", Self.describe(intent), source: Source.intents)
    let named = intent.recipients ?? []
    let people = named.isEmpty ? [Self.bosun(window: nil)] : named
    completion(people.map { INSendMessageRecipientResolutionResult.success(with: $0) })
  }

  func resolveContent(
    for intent: INSendMessageIntent,
    with completion: @escaping (INStringResolutionResult) -> Void
  ) {
    if let text = intent.content, !text.isEmpty {
      completion(.success(with: text))
    } else {
      completion(.needsValue())
    }
  }

  func handle(intent: INSendMessageIntent, completion: @escaping (INSendMessageIntentResponse) -> Void) {
    let conversation =
      intent.conversationIdentifier
      ?? intent.recipients?.first?.customIdentifier
      ?? "none"
    let (ask, matched) = Self.findAsk(intent, conversation: conversation)
    // Never `conv:none` (build 8): with no ask on this phone at all, "none", as the
    // shortcuts file an answer with no open ask.
    let askId = ask?.askId ?? "none"
    let deployment = ask?.deployment ?? Deployment.fallback
    let locked = !LockProbe.protectedDataAvailable()
    // An at-the-Mac ask takes no answer from the phone: nothing is filed, and Siri is told it failed.
    if VoiceAct.refusal(.reply, latest: ask, snoozed: 0, fetched: true) != nil {
      let refused = Recorder.event(
        "siri-reply",
        "conversation=\(conversation) askId=\(askId) deployment=\(deployment) result=at-mac",
        source: Source.intents, locked: locked)
      Task {
        _ = await withTimeout(3) { () -> Bool? in
          await Recorder.upload([refused], source: Source.intents)
          return true
        }
        completion(INSendMessageIntentResponse(code: .failure, userActivity: nil))
      }
      return
    }
    let answer = Recorder.answer(
      askId: askId, text: intent.content ?? "", via: "siri-reply",
      source: Source.intents, locked: locked, deployment: deployment,
      title: ask?.title ?? "", window: ask?.window ?? "")
    let event = Recorder.event(
      "siri-reply",
      "conversation=\(conversation) askId=\(askId) deployment=\(deployment) "
        + "found=\(ask != nil) matched=\(matched) protectedData=\(!locked) \(Self.describe(intent))",
      source: Source.intents, locked: locked)
    // Give the upload a few seconds, then answer Siri; the outbox keeps the rest.
    Task {
      _ = await withTimeout(3) { () -> Bool? in
        await Recorder.upload([answer, event], source: Source.intents)
        return true
      }
      completion(INSendMessageIntentResponse(code: .success, userActivity: nil))
    }
  }

  /// The ask a message answers, and how it was found:
  ///   conversation   the conversation id (a Reply to a notification), or a recipient's
  ///                  customIdentifier;
  ///   email-handle   the `email` donation's sender handle;
  ///   window:<name>  a recipient Siri made from speech, matched to a window loosely
  ///                  ("Orchestra" for orchestrator);
  ///   bosun          the spoken name "bosun": the latest ask of any window;
  ///   latest         nothing matched: the latest ask;
  ///   none           no ask on this phone.
  /// Past a notice, always, to a request still waiting that takes an answer (`NewestRequest`).
  static func findAsk(_ intent: INSendMessageIntent, conversation: String) -> (Ask?, String) {
    // The last fetch's too: a notice may have replaced a request as the latest and as its conversation's.
    let known = RecentAsksCache.load() + Conversations.all() + [LatestAsk.load()].compactMap { $0 }
    let waiting = Set(WaitingSet.shown(known).shown.map(\.askId))
    func waits(_ ask: Ask) -> Bool { waiting.contains(ask.askId) }
    let recipients = intent.recipients ?? []
    for id in [conversation] + recipients.compactMap(\.customIdentifier) {
      if let ask = Conversations.ask(for: id) {
        return (RecipientMatch.reply(to: ask, known: known, waits: waits), "conversation")
      }
    }
    if let ask = Conversations.ask(emailHandle: recipients.compactMap { $0.personHandle?.value }) {
      return (RecipientMatch.reply(to: ask, known: known, waits: waits), "email-handle")
    }
    let names = recipients.map(\.displayName) + [intent.speakableGroupName?.spokenPhrase].compactMap { $0 }
    let (ask, how) = RecipientMatch.pick(names: names, asks: known, waits: waits)
    return (ask, how)
  }

  /// Everything Siri handed over: each recipient (name, handle and its type,
  /// customIdentifier, isMe), the conversation, the group name and the content's length.
  static func describe(_ intent: INSendMessageIntent) -> String {
    let people = (intent.recipients ?? []).map { person in
      "{name=\(person.displayName) handle=\(person.personHandle?.value ?? "nil") "
        + "type=\(handleType(person.personHandle?.type)) custom=\(person.customIdentifier ?? "nil") "
        + "isMe=\(person.isMe)}"
    }
    return "recipients=\(intent.recipients == nil ? "nil" : "[\(people.joined(separator: ","))]") "
      + "conversation=\(intent.conversationIdentifier ?? "nil") "
      + "group=\(intent.speakableGroupName?.spokenPhrase ?? "nil") "
      + "sender=\(intent.sender?.customIdentifier ?? "nil") content=\"\(intent.content ?? "")\""
  }

  private static func handleType(_ personHandleType: INPersonHandleType?) -> String {
    switch personHandleType {
    case .none: return "nil"
    case .some(.unknown): return "unknown"
    case .some(.emailAddress): return "email"
    case .some(.phoneNumber): return "phone"
    case .some: return "other"
    }
  }

  private static func bosun(window: String?) -> INPerson {
    let id = Styler.conversationID(window: window ?? "orchestrator")
    return INPerson(
      personHandle: INPersonHandle(value: id, type: .unknown), nameComponents: nil,
      displayName: "bosun", image: nil, contactIdentifier: nil, customIdentifier: id)
  }
}
