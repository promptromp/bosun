// The relay's files in its state folder: `state.json` (the engine's `StateStore`), `status.json` and
// `relay.lock`. Each is written whole to a temp file made with mode 0600 beside it, flushed, then renamed over
// the old one, so a reader never sees half of one and nobody else can read it.
import Darwin
import Foundation

struct PrivateFileError: Error, CustomStringConvertible {
  var path: String
  var code: Int32
  var description: String { "\(path): \(String(cString: strerror(code)))" }
}

enum PrivateFile {
  static func write(_ data: Data, to url: URL) throws {
    let temp = url.deletingLastPathComponent().appendingPathComponent(
      ".\(url.lastPathComponent).\(getpid()).tmp")
    let fd = open(temp.path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0o600)
    guard fd >= 0 else { throw PrivateFileError(path: temp.path, code: errno) }
    let written = writeAll(fd, data) && fsync(fd) == 0
    let code = errno
    close(fd)
    guard written, rename(temp.path, url.path) == 0 else {
      let failure = PrivateFileError(path: url.path, code: written ? errno : code)
      unlink(temp.path)
      throw failure
    }
  }

  private static func writeAll(_ fd: Int32, _ data: Data) -> Bool {
    data.withUnsafeBytes { buffer in
      var offset = 0
      while offset < buffer.count {
        let count = Darwin.write(fd, buffer.baseAddress?.advanced(by: offset), buffer.count - offset)
        if count < 0 && errno == EINTR { continue }
        guard count > 0 else { return false }
        offset += count
      }
      return true
    }
  }

  /// The state folder, made with mode 0700 when it is missing.
  static func makeFolder(_ url: URL) throws {
    try FileManager.default.createDirectory(
      at: url, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
  }
}

/// The engine's state in `<state>/state.json`. A file that can't be read or doesn't decode is set aside as
/// `state.json.bad` (one copy, replaced by the next) and the relay starts from an empty state, saying so on
/// standard error.
struct FileStateStore: StateStore {
  let file: URL

  init(folder: URL) {
    file = folder.appendingPathComponent("state.json")
  }

  /// A file that exists but can't be read is set aside too, so the next save never overwrites it unsaid.
  func load() -> RelayState {
    guard FileManager.default.fileExists(atPath: file.path) else { return RelayState() }
    if let data = try? Data(contentsOf: file), let state = RelayState.read(data) { return state }
    let aside = file.appendingPathExtension("bad")
    let moved = rename(file.path, aside.path) == 0
    let what = moved ? "set aside as \(aside.lastPathComponent)" : "could not be set aside"
    FileHandle.standardError.write(
      Data("bosun relay: \(file.path) couldn't be read, \(what); starting empty\n".utf8))
    return RelayState()
  }

  func save(_ state: RelayState) throws {
    try PrivateFile.write(RelayState.encode(state), to: file)
  }
}
