// Dictate in the chat composer (the compose sheet and an item's reply box): what is said is added after what the box
// already holds, through the same listener as Answer by voice (`VoiceListener`, its engine as Settings chose).
// Nothing is sent by it.
import SwiftUI

@MainActor
final class ComposeDictation: ObservableObject {
  @Published private(set) var listening = false
  /// Why listening could not start, shown under the box.
  @Published var problem: String?
  private let listener = VoiceListener()

  /// Starts listening; `update` gets the box's text: `before`, then what was said so far.
  func start(before: String, update: @escaping @MainActor (String) -> Void) async {
    guard !listening else { return }
    problem = nil
    let prefix = before.isEmpty || before.hasSuffix(" ") || before.hasSuffix("\n") ? before : before + " "
    let (engine, notes) = await listener.start(
      choice: VoiceEngineChoice.current == .text ? .auto : VoiceEngineChoice.current,
      onUpdate: { said in Task { @MainActor in update(prefix + said) } },
      onError: { [weak self] message in
        Task { @MainActor in
          Recorder.note("compose-dictate-error", message, source: Source.app)
          await self?.stop()
        }
      })
    if engine == nil {
      problem = "Dictation didn't start. Type it instead."
      Recorder.note("compose-dictate-error", notes.joined(separator: "; "), source: Source.app)
    } else {
      listening = true
    }
  }

  func stop() async {
    guard listening else { return }
    listening = false
    await listener.stop()
  }
}
