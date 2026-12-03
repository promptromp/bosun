import Foundation

/// Whether a Siri phrase that records an answer may run now. With "Approve by voice needs Face ID" on
/// (the default) and the phone locked, the phrases that don't ask iOS for Face ID record nothing and
/// reply with what to do instead.
enum SiriGate {
    enum Intent: Sendable { case approve, answer }

    /// The reply to give instead of recording, or nil when the phrase may run.
    static func refusal(for intent: Intent, approveNeedsFaceID: Bool, protectedDataAvailable: Bool) -> String? {
        guard approveNeedsFaceID, !protectedDataAvailable else { return nil }
        switch intent {
        case .approve: return "Approvals need Face ID. Say “Securely approve in bosun”."
        case .answer: return "Unlock your iPhone to answer bosun."
        }
    }
}
