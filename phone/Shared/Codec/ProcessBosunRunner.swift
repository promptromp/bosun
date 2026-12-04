// The relay's real `BosunRunner`: runs the bosun program as a child process. Mac only: the iPhone app
// compiles the same sources and has no processes to start.
#if os(macOS)
  import Darwin
  import Foundation

  /// Runs `bosun` for the relay. `run` puts the child in its own process group, so that a timeout stops
  /// whatever the command started too; `startDetached` puts it in its own session, so that it outlives the
  /// relay's group and is never waited for.
  ///
  /// The child's environment is `environment` and nothing else, and its argv[0] is the program's path.
  struct ProcessBosunRunner: BosunRunner {
    let bosun: URL
    let environment: [String: String]

    func run(_ args: [String], input: String?, timeout: TimeInterval) async -> RunResult {
      let job = ChildRun(spec: spec(args), input: input, timeout: timeout)
      return await withCheckedContinuation { continuation in
        DispatchQueue.global(qos: .utility).async { continuation.resume(returning: job.execute()) }
      }
    }

    func startDetached(_ args: [String]) -> Bool {
      guard let pid = try? Spawner.spawn(spec(args), group: .ownSession, stdio: .devNull) else {
        return false
      }
      // Nobody waits for it, so a thread does, or it would stay a zombie until the relay exits.
      Thread.detachNewThread {
        var status: Int32 = 0
        while waitpid(pid, &status, 0) == -1 && errno == EINTR {}
      }
      return true
    }

    private func spec(_ args: [String]) -> ChildSpec {
      ChildSpec(path: bosun.path, arguments: args, environment: environment)
    }
  }

  private struct ChildSpec: Sendable {
    var path: String
    var arguments: [String]
    var environment: [String: String]
  }

  private struct SpawnError: Error {
    var code: Int32
    var text: String { String(cString: strerror(code)) }
  }

  private enum Stdio {
    case pipes(stdin: Int32, stdout: Int32, stderr: Int32)
    case devNull
  }

  private enum Group {
    case ownGroup, ownSession
  }

  private enum Spawner {
    /// Starts the program with only the descriptors `stdio` names, default signal handling and no blocked signals.
    static func spawn(_ spec: ChildSpec, group: Group, stdio: Stdio) throws(SpawnError) -> pid_t {
      var attributes: posix_spawnattr_t?
      var actions: posix_spawn_file_actions_t?
      posix_spawnattr_init(&attributes)
      posix_spawn_file_actions_init(&actions)
      defer {
        posix_spawnattr_destroy(&attributes)
        posix_spawn_file_actions_destroy(&actions)
      }
      var defaults = sigset_t()
      var mask = sigset_t()
      sigfillset(&defaults)
      sigemptyset(&mask)
      posix_spawnattr_setsigdefault(&attributes, &defaults)
      posix_spawnattr_setsigmask(&attributes, &mask)
      posix_spawnattr_setpgroup(&attributes, 0)
      let placement = group == .ownGroup ? POSIX_SPAWN_SETPGROUP : POSIX_SPAWN_SETSID
      let flags = placement | POSIX_SPAWN_SETSIGDEF | POSIX_SPAWN_SETSIGMASK | POSIX_SPAWN_CLOEXEC_DEFAULT
      posix_spawnattr_setflags(&attributes, Int16(flags))
      redirect(stdio, in: &actions)

      var pid: pid_t = 0
      let code = withCStrings([spec.path] + spec.arguments) { argv in
        withCStrings(spec.environment.map { "\($0.key)=\($0.value)" }) { envp in
          posix_spawn(&pid, spec.path, &actions, &attributes, argv, envp)
        }
      }
      guard code == 0 else { throw SpawnError(code: code) }
      return pid
    }

    private static func redirect(_ stdio: Stdio, in actions: inout posix_spawn_file_actions_t?) {
      switch stdio {
      case .devNull:
        posix_spawn_file_actions_addopen(&actions, 0, "/dev/null", O_RDONLY, 0)
        posix_spawn_file_actions_addopen(&actions, 1, "/dev/null", O_WRONLY, 0)
        posix_spawn_file_actions_addopen(&actions, 2, "/dev/null", O_WRONLY, 0)
      case .pipes(let input, let output, let errors):
        posix_spawn_file_actions_adddup2(&actions, input, 0)
        posix_spawn_file_actions_adddup2(&actions, output, 1)
        posix_spawn_file_actions_adddup2(&actions, errors, 2)
      }
    }

    private static func withCStrings<Result>(
      _ strings: [String], _ body: ([UnsafeMutablePointer<CChar>?]) -> Result
    ) -> Result {
      var pointers: [UnsafeMutablePointer<CChar>?] = strings.map { strdup($0) }
      pointers.append(nil)
      defer { for pointer in pointers { free(pointer) } }
      return body(pointers)
    }
  }

  /// The three pipes of a run: the child's ends and the relay's.
  private struct ChildPipes {
    var childInput: Int32, parentInput: Int32
    var parentOutput: Int32, childOutput: Int32
    var parentErrors: Int32, childErrors: Int32

    init?() {
      var made: [(read: Int32, write: Int32)] = []
      for _ in 0..<3 {
        var ends: [Int32] = [-1, -1]
        guard pipe(&ends) == 0 else {
          for pair in made {
            close(pair.read)
            close(pair.write)
          }
          return nil
        }
        made.append((ends[0], ends[1]))
      }
      (childInput, parentInput) = made[0]
      (parentOutput, childOutput) = (made[1].read, made[1].write)
      (parentErrors, childErrors) = (made[2].read, made[2].write)
    }

    func closeChildEnds() {
      close(childInput)
      close(childOutput)
      close(childErrors)
    }

    func closeAll() {
      closeChildEnds()
      close(parentInput)
      close(parentOutput)
      close(parentErrors)
    }
  }

  /// The relay's ends of a run's pipes: writes the input and collects both outputs in one poll loop, so that
  /// a child that fills one pipe while the relay writes another cannot hang.
  private struct PipeExchange {
    private enum Stream { case input, output, errors }

    private var inputFd: Int32
    private var outputFd: Int32
    private var errorsFd: Int32
    private var pending: Data
    private var written = 0
    private(set) var output = Data()
    private(set) var errors = Data()

    init(pipes: ChildPipes, input: Data) {
      inputFd = pipes.parentInput
      outputFd = pipes.parentOutput
      errorsFd = pipes.parentErrors
      pending = input
      for descriptor in [inputFd, outputFd, errorsFd] {
        _ = fcntl(descriptor, F_SETFL, fcntl(descriptor, F_GETFL) | O_NONBLOCK)
      }
      // A child that stops reading gets EPIPE here, not a SIGPIPE that would end the relay.
      _ = fcntl(inputFd, F_SETNOSIGPIPE, 1)
      if pending.isEmpty { closeInput() }
    }

    /// Waits up to `milliseconds` for something to do, then does it.
    mutating func pump(milliseconds: Int32) {
      var polled: [pollfd] = []
      var streams: [Stream] = []
      for (stream, descriptor) in [(Stream.input, inputFd), (.output, outputFd), (.errors, errorsFd)]
      where descriptor >= 0 {
        let events = stream == .input ? POLLOUT : POLLIN
        polled.append(pollfd(fd: descriptor, events: Int16(events), revents: 0))
        streams.append(stream)
      }
      guard !polled.isEmpty else {
        usleep(UInt32(milliseconds) * 1000)
        return
      }
      _ = poll(&polled, nfds_t(polled.count), milliseconds)
      for (index, entry) in polled.enumerated() where entry.revents != 0 { service(streams[index]) }
    }

    /// Takes what is in the pipes now (the child is gone, so nothing more is coming that we need to wait for).
    mutating func drain() {
      service(.output)
      service(.errors)
    }

    mutating func closeAll() {
      closeInput()
      if outputFd >= 0 { close(outputFd) }
      if errorsFd >= 0 { close(errorsFd) }
      outputFd = -1
      errorsFd = -1
    }

    private mutating func service(_ stream: Stream) {
      switch stream {
      case .input:
        writeSome()
      case .output:
        if Self.read(from: outputFd, into: &output) { closeOutput() }
      case .errors:
        if Self.read(from: errorsFd, into: &errors) { closeErrors() }
      }
    }

    private mutating func writeSome() {
      guard inputFd >= 0 else { return }
      let count = pending.withUnsafeBytes { all -> Int in
        let rest = UnsafeRawBufferPointer(rebasing: all[written...])
        guard let base = rest.baseAddress else { return 0 }
        return write(inputFd, base, rest.count)
      }
      if count > 0 {
        written += count
        if written >= pending.count { closeInput() }
      } else if count < 0 && errno != EAGAIN && errno != EINTR {
        closeInput()
      }
    }

    /// Reads what is there. True when the pipe has ended (or failed) and should be closed.
    private static func read(from descriptor: Int32, into data: inout Data) -> Bool {
      guard descriptor >= 0 else { return false }
      var buffer = [UInt8](repeating: 0, count: 16_384)
      while true {
        let count = Darwin.read(descriptor, &buffer, buffer.count)
        if count > 0 {
          data.append(contentsOf: buffer[0..<count])
        } else if count == 0 {
          return true
        } else if errno == EINTR {
          continue
        } else {
          return errno != EAGAIN
        }
      }
    }

    private mutating func closeInput() {
      if inputFd >= 0 { close(inputFd) }
      inputFd = -1
    }

    private mutating func closeOutput() {
      if outputFd >= 0 { close(outputFd) }
      outputFd = -1
    }

    private mutating func closeErrors() {
      if errorsFd >= 0 { close(errorsFd) }
      errorsFd = -1
    }
  }

  /// One `run`: starts the child, feeds and reads it, ends it at the deadline, reaps it.
  private struct ChildRun {
    /// How long a child gets between SIGTERM and SIGKILL.
    static let killGrace: Duration = .seconds(5)
    static let pollInterval: Int32 = 50
    static let errorLineLimit = 300

    let spec: ChildSpec
    let input: String?
    let timeout: TimeInterval

    private typealias Deadline = ContinuousClock.Instant

    private enum Ending {
      case running
      case exited(Int32)
      case lost, timedOut
    }

    func execute() -> RunResult {
      guard let pipes = ChildPipes() else { return Self.notStarted("could not make pipes") }
      let pid: pid_t
      do {
        pid = try Spawner.spawn(
          spec, group: .ownGroup,
          stdio: .pipes(stdin: pipes.childInput, stdout: pipes.childOutput, stderr: pipes.childErrors))
      } catch {
        pipes.closeAll()
        return Self.notStarted(error.text)
      }
      pipes.closeChildEnds()
      var exchange = PipeExchange(pipes: pipes, input: Data((input ?? "").utf8))
      let deadline = ContinuousClock.now + .seconds(max(timeout, 0))
      let ending = Self.wait(for: pid, exchange: &exchange, deadline: deadline)
      if case .timedOut = ending { Self.stop(group: pid, exchange: &exchange) }
      exchange.drain()
      exchange.closeAll()
      let exit = Self.exitCode(of: ending)
      return RunResult(
        exit: exit, stdout: exchange.output,
        lastErrorLine: exit == nil ? why(ending) : Self.lastLine(of: exchange.errors))
    }

    private static func notStarted(_ reason: String) -> RunResult {
      RunResult(exit: nil, stdout: Data(), lastErrorLine: "couldn't start: \(reason)", started: false)
    }

    /// Why a run that started has no exit status, in the runner's words rather than bosun's last line.
    private func why(_ ending: Ending) -> String {
      switch ending {
      case .timedOut: "timed out after \(Int(timeout.rounded(.up))) s"
      case .exited(let status): "killed by signal \(status & 0x7f)"
      case .lost, .running: "the relay lost track of bosun's process"
      }
    }

    private static func wait(for pid: pid_t, exchange: inout PipeExchange, deadline: Deadline) -> Ending {
      while true {
        exchange.pump(milliseconds: pollInterval)
        switch reap(pid) {
        case .running:
          if ContinuousClock.now >= deadline { return .timedOut }
        case let ending:
          return ending
        }
      }
    }

    private static func reap(_ pid: pid_t) -> Ending {
      var status: Int32 = 0
      let result = waitpid(pid, &status, WNOHANG)
      if result == pid { return .exited(status) }
      if result == -1 && errno == ECHILD { return .lost }
      return .running
    }

    /// SIGTERM to the child's group, SIGKILL if the child is still there after the grace, then reaps it.
    private static func stop(group pid: pid_t, exchange: inout PipeExchange) {
      kill(-pid, SIGTERM)
      let giveUp = ContinuousClock.now + killGrace
      while ContinuousClock.now < giveUp {
        guard case .running = reap(pid) else { return }
        exchange.pump(milliseconds: pollInterval)
      }
      kill(-pid, SIGKILL)
      var status: Int32 = 0
      while waitpid(pid, &status, 0) == -1 && errno == EINTR {}
    }

    /// The exit status, or nil when the child timed out, was lost or died of a signal.
    private static func exitCode(of ending: Ending) -> Int32? {
      guard case .exited(let status) = ending, status & 0x7f == 0 else { return nil }
      return (status >> 8) & 0xff
    }

    private static func lastLine(of data: Data) -> String {
      let lines = (String(bytes: data, encoding: .utf8) ?? "")
        .split(whereSeparator: \.isNewline)
        .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
      return String((lines.last { !$0.isEmpty } ?? "").prefix(errorLineLimit))
    }
  }
#endif
