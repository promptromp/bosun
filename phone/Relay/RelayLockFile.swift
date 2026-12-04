// The relay's lock: an exclusive `flock` on `<state>/relay.flock`, which the running copy holds for its life and
// the kernel frees when it dies, and `<state>/relay.lock` beside it, which says who holds it (pid, start, build)
// for people and `status`, never deciding anything.
import Darwin
import Foundation

enum LockAttempt {
  /// This process holds the flock now, through this descriptor: never close it.
  case taken(Int32)
  case heldByAnother
  /// The file can't be opened or locked; the reason is one line.
  case failed(String)
}

enum LockFile {
  /// Tries the flock without waiting. The descriptor is close-on-exec, so no child (a detached `bosun update`
  /// included) keeps the lock after the relay is gone.
  static func take(_ url: URL) -> LockAttempt {
    let fd = open(url.path, O_RDWR | O_CREAT | O_CLOEXEC, 0o600)
    guard fd >= 0 else { return .failed("can't open \(url.path): \(String(cString: strerror(errno)))") }
    if flock(fd, LOCK_EX | LOCK_NB) == 0 { return .taken(fd) }
    let code = errno
    close(fd)
    if code == EWOULDBLOCK { return .heldByAnother }
    return .failed("can't lock \(url.path): \(String(cString: strerror(code)))")
  }

  /// Whether a process holds the flock: a missing file means none. A free lock is taken and freed at once.
  static func heldByAnother(_ url: URL) -> Bool {
    let fd = open(url.path, O_RDONLY | O_CLOEXEC)
    guard fd >= 0 else { return false }
    defer { close(fd) }
    if flock(fd, LOCK_EX | LOCK_NB) == 0 {
      flock(fd, LOCK_UN)
      return false
    }
    return errno == EWOULDBLOCK
  }

  static func read(_ url: URL) -> LockInfo? {
    (try? Data(contentsOf: url)).flatMap(RelayLock.decode)
  }

  static func write(_ info: LockInfo, to url: URL) throws {
    try PrivateFile.write(RelayLock.encode(info), to: url)
  }

  /// Removes `relay.lock` only while it still names this process.
  static func removeIfMine(_ url: URL) {
    if read(url)?.pid == getpid() { unlink(url.path) }
  }
}
