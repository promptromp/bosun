// The demo Mac taking the phone's replies on an item (task:2026-12-08/2mr6nc), in the steps a real Mac goes through,
// so the UI tests can watch an open item page follow them: the record done a second after its save, the reply in
// the item's thread a second later (the Mac's report comes after its commands), then bosun's answer, after the reads
// that follow a send have ended, so that only the open page's own refresh can show it.
import Foundation

extension DemoData {
  static let replyTaken: TimeInterval = 1
  static let replyListed: TimeInterval = 2
  static let replyAnswered: TimeInterval = 6
  static let replyAnswer = "Noted, and passed on to api."

  /// The record as the demo Mac leaves it: a reply still requested is done `replyTaken` after its save.
  static func taken(_ command: Command, now: Date) -> Command {
    guard let item = command.args["item"], command.state == .requested,
      now.timeIntervalSince(command.requestedAt) >= replyTaken
    else { return command }
    var done = command
    done.state = .done
    done.result = ComposeAnswer(item: item, state: .noted).result
    done.finishedAt = command.requestedAt.addingTimeInterval(replyTaken)
    return done
  }

  /// The Macs with each reply sent so far in its item's thread once listed, and bosun's answer once given.
  static func withReplies(_ macs: [MacRecord], sent: [Command], now: Date) -> [MacRecord] {
    macs.map { mac in
      var mac = mac
      for command in sent where Deployment.clean(command.deployment) == Deployment.clean(mac.deployment) {
        guard let itemId = command.args["item"],
          let index = mac.status.items.firstIndex(where: { $0.id == itemId })
        else { continue }
        let saved = command.requestedAt
        if now.timeIntervalSince(saved) >= replyListed {
          // The report that lists it, saved after the record's finish, as a real Mac's is.
          mac.reportedAt = max(mac.reportedAt, saved.addingTimeInterval(replyListed))
          mac.status.items[index].thread.append(
            ComposedEntry(
              at: saved.addingTimeInterval(replyTaken), from: .you, text: command.args["text"] ?? ""))
        }
        if now.timeIntervalSince(saved) >= replyAnswered {
          mac.status.items[index].thread.append(
            ComposedEntry(at: saved.addingTimeInterval(replyAnswered), from: .bosun, text: replyAnswer))
        }
      }
      return mac
    }
  }
}
