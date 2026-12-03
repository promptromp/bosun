import Foundation

enum AppMode {
    /// True only in a DEBUG build launched with `-bosunDemo`; the app then does no CloudKit
    /// (`BosunConfig.containerID` is empty, which every CloudKit path already refuses).
    static let demo = BosunConfig.demo
}
