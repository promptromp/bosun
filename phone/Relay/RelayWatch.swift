// The report's `watch` folders: a file-system source on each, which tells the loop when one was written to, so
// the next tick runs the report at once. Used only on the loop's queue.
import Darwin
import Foundation

final class FolderWatch {
  private let queue: DispatchQueue
  private let changed: @Sendable () -> Void
  /// The folders asked for last, armed or not.
  private var folders: [String] = []
  private var sources: [DispatchSourceFileSystemObject] = []

  init(queue: DispatchQueue, changed: @escaping @Sendable () -> Void) {
    self.queue = queue
    self.changed = changed
  }

  /// Watches `wanted` instead, when it differs from the last list. A folder that doesn't exist is skipped, and
  /// tried again when the list changes next.
  func arm(_ wanted: [String]) {
    guard wanted != folders else { return }
    folders = wanted
    // Each source's cancel handler closes its descriptor.
    for source in sources { source.cancel() }
    sources = wanted.compactMap(source(for:))
  }

  private func source(for path: String) -> DispatchSourceFileSystemObject? {
    let fd = open(path, O_EVTONLY | O_CLOEXEC)
    guard fd >= 0 else { return nil }
    let source = DispatchSource.makeFileSystemObjectSource(
      fileDescriptor: fd, eventMask: .write, queue: queue)
    source.setEventHandler(handler: changed)
    source.setCancelHandler { close(fd) }
    source.resume()
    return source
  }
}
