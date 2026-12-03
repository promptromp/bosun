import Foundation

/// The owner's Siri choices, in the App Group's defaults so the intents (same process) and the app agree.
/// Demo mode uses its own suite, so a demo run never changes the real setting.
enum SiriSettings {
    private static let key = "siriApproveNeedsFaceID"

    private static var defaults: UserDefaults {
        let name = BosunConfig.demo ? BosunConfig.appGroup + ".demo" : BosunConfig.appGroup
        // An unsigned Simulator build has no group id: fall back to the app's own defaults.
        return (name.isEmpty ? nil : UserDefaults(suiteName: name)) ?? .standard
    }

    /// "Approve by voice needs Face ID": on by default.
    static var approveNeedsFaceID: Bool {
        get { defaults.object(forKey: key) as? Bool ?? true }
        set { defaults.set(newValue, forKey: key) }
    }
}
