// PhoneModel's descriptions of the system's permission and setting values, for the status rows.
import AVFAudio
import Intents
import Speech
import UserNotifications

extension PhoneModel {
  static func describe(_ status: UNAuthorizationStatus) -> String {
    switch status {
    case .notDetermined: return "notDetermined"
    case .denied: return "denied"
    case .authorized: return "authorized"
    case .provisional: return "provisional"
    case .ephemeral: return "ephemeral"
    @unknown default: return "unknown(\(status.rawValue))"
    }
  }

  static func describe(_ setting: UNNotificationSetting) -> String {
    switch setting {
    case .notSupported: return "notSupported"
    case .disabled: return "disabled"
    case .enabled: return "enabled"
    @unknown default: return "unknown(\(setting.rawValue))"
    }
  }

  static func describe(_ permission: AVAudioApplication.recordPermission) -> String {
    switch permission {
    case .undetermined: return "undetermined"
    case .denied: return "denied"
    case .granted: return "granted"
    @unknown default: return "unknown(\(permission.rawValue))"
    }
  }

  static func describe(_ status: SFSpeechRecognizerAuthorizationStatus) -> String {
    switch status {
    case .notDetermined: return "notDetermined"
    case .denied: return "denied"
    case .restricted: return "restricted"
    case .authorized: return "authorized"
    @unknown default: return "unknown(\(status.rawValue))"
    }
  }

  static func describe(_ status: INSiriAuthorizationStatus) -> String {
    switch status {
    case .notDetermined: return "notDetermined"
    case .restricted: return "restricted"
    case .denied: return "denied"
    case .authorized: return "authorized"
    @unknown default: return "unknown(\(status.rawValue))"
    }
  }
}
