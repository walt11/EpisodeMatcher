import AppKit
import Combine
import SwiftUI
import UserNotifications

typealias JSON = [String: Any]
extension Dictionary where Key == String, Value == Any {
  func text(_ key: String) -> String { self[key] as? String ?? "" }
  func int(_ key: String) -> Int { self[key] as? Int ?? 0 }
  func num(_ key: String) -> Double { (self[key] as? NSNumber)?.doubleValue ?? 0 }
  func obj(_ key: String) -> JSON { self[key] as? JSON ?? [:] }
  func list(_ key: String) -> [JSON] { self[key] as? [JSON] ?? [] }
}
struct Job: Codable, Identifiable {
  var id = UUID()
  var showID = 0, season = 1, variants = 1
  var title = "", folder = "", output = "", refs = "", poster = ""
  var recursive = true, importOld = false
  var device = "auto", model = "small", audio = "auto"
  var files = [String]()
  var observed = [String: String]()
  var request: JSON {
    var result =
      (try? JSONSerialization.jsonObject(with: JSONEncoder().encode(self)) as? JSON) ?? [:]
    result.removeValue(forKey: "observed")
    return result
  }
}
enum Page: String, CaseIterable {
  case scan = "Set Up Scan"
  case review = "Review Matches"
  case queue = "Scan Queue"
  case history = "Scan History"
  case watch = "Watched Folders"
  case log = "Activity"
  var icon: String {
    switch self {
    case .scan: "plus.rectangle.on.folder"
    case .review: "list.bullet.rectangle"
    case .queue: "square.stack.3d.up"
    case .history: "clock.arrow.circlepath"
    case .watch: "folder.badge.gearshape"
    case .log: "waveform.path.ecg"
    }
  }
}
struct RunError: LocalizedError {
  let errorDescription: String?
  init(_ value: String) { errorDescription = value }
}
let appSupport = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
  .appendingPathComponent("Episode Matcher")
let worker = Bundle.main.bundleURL.appendingPathComponent("Contents/MacOS/EpisodeWorker")
let mediaTools = Bundle.main.bundleURL.appendingPathComponent("Contents/Frameworks/media-tools")
let defaultPattern = "{show} - {code} - {title}"
func code(_ n: Int) -> String { String(format: "E%02d", n) }
func timestamp(_ seconds: Double) -> String {
  String(format: "%d:%02d", Int(seconds) / 60, Int(seconds) % 60)
}
func fileName(_ path: String) -> String { URL(fileURLWithPath: path).lastPathComponent }

@MainActor final class Store: ObservableObject {
  @Published var page: Page = .scan
  @Published var job = Job()
  @Published var inventory = [MediaFile]()
  @Published var included = Set<String>()
  @Published var indexing = false
  @Published var folderError = ""
  @Published var fileSelection = Set<String>()
  @Published var confirmReset = false
  @Published var optionsOpen = false
  @Published var searchIssue = ""
  @Published var completed = [FinishedScan]()
  @Published var skipped = Set<Int>()
  @Published var settingsTab = 0
  var drafts = [String: ReviewDraft]()
  var indexTask: Task<Void, Never>?
  var indexID = UUID()
  @Published var query = ""
  @Published var shows = [JSON]()
  @Published var jobs = [Job]() { didSet { save(jobs, "queue") } }
  @Published var watches = [Job]() { didSet { save(watches, "watches") } }
  @Published var running = false
  @Published var paused = false
  @Published var busy = ""
  @Published var status = "Ready"
  @Published var progress = 0.0
  @Published var logs = [String]()
  @Published var error: String?
  @Published var info = ""
  @Published var history = [JSON]()
  @Published var models = [String]()
  @Published var plan = JSON()
  @Published var planPath = ""
  @Published var focus = 0
  @Published var assigned = [String: Int]()
  @Published var verified = [String: Int]()
  @Published var preview = JSON()
  @Published var pending = JSON()
  @Published var confirm = false
  @Published var journal = ""
  @Published var historical = false
  @Published var dvd = ""
  @Published var sidecars = false
  @Published var pattern = defaultPattern
  @Published var fresh = Set<String>()
  @Published var automatic = false
  @Published var updateReady = false
  @Published var quota = UserDefaults.standard.string(forKey: "quota") ?? "No downloads yet"
  private var process: Process?, cancelling = false, started = false, watching = false
  private var seen = [UUID: [String: String]]()
  var active: Bool { !busy.isEmpty }
  var meta: JSON { plan.obj("metadata") }
  var rows: [JSON] { plan.list("rows") }
  var episodes: [JSON] { meta.list("episodes") }
  var focused: JSON { rows.first { $0.int("id") == focus } ?? [:] }
  var missing: [Int] { episodes.map { $0.int("episode") }.filter { !assigned.values.contains($0) } }
  var scoreCount: Int { rows.filter { $0.text("status") == "high" }.count }
  var isScan: Bool { busy == "scan" }
  var canCancel: Bool { ["scan", "download", "search"].contains(busy) }
  func save(_ jobs: [Job], _ key: String) {
    UserDefaults.standard.set(try? JSONEncoder().encode(jobs), forKey: key)
  }
  func load(_ key: String) -> [Job] {
    guard let data = UserDefaults.standard.data(forKey: key) else { return [] }
    return (try? JSONDecoder().decode([Job].self, from: data)) ?? []
  }
  func start() {
    guard !started else { return }
    started = true
    setAppearance(UserDefaults.standard.string(forKey: "appearance") ?? "System")
    updateReady = EMStart() != 0
    automatic = EMAutomatic() != 0
    if CommandLine.arguments.contains("--native-test")
      || CommandLine.arguments.contains("--check-updates")
    {
      return
    }
    jobs = load("queue")
    watches = load("watches")
    pattern = UserDefaults.standard.string(forKey: "pattern") ?? defaultPattern
    if !jobs.isEmpty {
      page = .queue
      status = "Previous queue restored. Resume when ready."
    }
    Task {
      while !Task.isCancelled {
        try? await Task.sleep(for: .seconds(30))
        await pollWatches()
      }
    }
  }
  func note(_ value: String) {
    status = value
    logs.append(Date().formatted(date: .omitted, time: .standard) + "  " + value)
    if logs.count > 500 { logs.removeFirst() }
  }
  func event(_ value: JSON) {
    if let remaining = value["quota"] as? Int {
      quota = "\(remaining) remaining • " + Date().formatted(date: .abbreviated, time: .shortened)
      UserDefaults.standard.set(quota, forKey: "quota")
    }
    if !value.text("log").isEmpty { note(value.text("log")) }
    if value["progress"] is NSNumber {
      progress = value.num("progress")
      NSApp.dockTile.badgeLabel = "\(Int(progress*100))%"
    }
  }
  // A separate process isolates media decoding and Whisper from the UI.
  func call(_ op: String, _ payload: JSON = [:], silent: Bool = false) async throws -> JSON {
    guard !active else { throw RunError("Wait for the current task to finish.") }
    var q = payload
    q["op"] = op
    let bytes = try JSONSerialization.data(withJSONObject: q)
    let p = Process()
    let input = Pipe()
    let output = Pipe()
    p.executableURL = worker
    p.arguments = ["--desktop"]
    p.standardInput = input
    p.standardOutput = output
    p.standardError = FileHandle.nullDevice
    busy = op
    EMBusy(1)
    process = p
    progress = 0
    cancelling = false
    if !silent {
      note(
        [
          "scan": "Scanning season…", "search": "Finding series…", "apply": "Updating filenames…",
          "preview": "Checking files…", "download": "Preparing download…",
          "volume": "Testing folders…", "save": "Verifying credentials…",
        ][op] ?? "Working…")
    }
    defer {
      process = nil
      busy = ""
      paused = false
      NSApp.dockTile.badgeLabel = nil
      EMBusy(0)
    }
    try p.run()
    let reader = output.fileHandleForReading
    let result = try await Task.detached { [weak self] () throws -> Data in
      try input.fileHandleForWriting.write(contentsOf: bytes)
      try input.fileHandleForWriting.close()
      var buffer = Data()
      var final = Data()
      while true {
        let data = reader.availableData
        if data.isEmpty { break }
        buffer.append(data)
        while let end = buffer.firstIndex(of: 10) {
          let line = Data(buffer[..<end])
          buffer.removeSubrange(...end)
          guard let object = try? JSONSerialization.jsonObject(with: line) as? JSON else {
            continue
          }
          if object["result"] != nil || object["error"] != nil {
            final = line
          } else {
            await self?.event(object)
          }
        }
      }
      p.waitUntilExit()
      return final
    }.value
    if cancelling { throw RunError("Cancelled. The queue is saved.") }
    guard let message = try? JSONSerialization.jsonObject(with: result) as? JSON else {
      throw RunError(
        "The worker stopped. Inspect the activity and any rename journal before retrying.")
    }
    if let problem = message["error"] as? String { throw RunError(problem) }
    if !silent { note("Ready") }
    return message.obj("result")
  }
  func perform(_ op: String, _ q: JSON = [:], then: @escaping (JSON) -> Void) {
    Task {
      do { then(try await call(op, q)) } catch {
        note(error.localizedDescription)
        self.error = error.localizedDescription
      }
    }
  }
  func signal(_ value: Int32) {
    guard let p = process, p.isRunning else { return }
    let pid = p.processIdentifier
    if pid > 1 { kill(getpgid(pid) == pid ? -pid : pid, value) }
  }
  func pause() {
    guard isScan else { return }
    signal(paused ? SIGCONT : SIGSTOP)
    paused.toggle()
    note(paused ? "Scan paused" : "Resuming scan…")
  }
  func stop() {
    guard canCancel else { return }
    running = false
    cancelling = true
    if paused { signal(SIGCONT) }
    signal(SIGTERM)
  }
  func lookup() {
    let term = query.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !active, !term.isEmpty else { return }
    shows = []
    searchIssue = ""
    job.showID = 0
    Task {
      do {
        let found = try await call("search", ["query": term])
        guard query.trimmingCharacters(in: .whitespacesAndNewlines) == term else { return }
        shows = found.list("shows")
        if shows.count == 1 {
          choose(shows[0])
        } else if shows.isEmpty {
          searchIssue = "No series found. Try a shorter title or add a year."
        }
      } catch {
        if !cancelling {
          searchIssue = error.localizedDescription
          note(searchIssue)
        }
      }
    }
  }
  func choose(_ show: JSON) {
    job.showID = show.int("id")
    job.title = show.text("name")
    job.poster = show.text("poster_path")
    query = job.title
    shows = []
  }
  func add(_ mode: String) {
    guard ready else {
      error = nextStep
      return
    }
    var next = job
    next.id = UUID()
    next.files = included.sorted()
    if mode == "watch" {
      guard allFolder else {
        error = "Select the entire folder to watch it."
        return
      }
      next.files = []
      if watches.contains(where: { $0.folder == next.folder }) {
        error = "That folder is already watched."
        return
      }
      watches.append(next)
      page = .watch
    } else {
      if jobs.contains(where: {
        $0.showID == next.showID && $0.season == next.season && $0.folder == next.folder
          && Set($0.files) == Set(next.files)
      }) {
        page = .queue
        if mode == "scan" { runQueue() } else { note("This season is already queued.") }
        return
      }
      jobs.append(next)
      if mode == "scan" {
        runQueue()
      } else {
        page = .queue
        note("Added \(next.title) • Season \(next.season) to queue")
      }
    }
  }
  func display(_ result: JSON, history: Bool = false) {
    if fresh.contains(planPath) && !historical { drafts[planPath] = ReviewDraft(store: self) }
    plan = result.obj("plan")
    planPath = result.text("path")
    historical = history
    skipped = []
    verified = [:]
    assigned = [:]
    dvd = ""
    journal = ""
    sidecars = false
    if !history {
      for row in rows where row.text("status") == "high" {
        assigned[String(row.int("id"))] = row.list("candidates").first?.int("episode")
      }
    }
    focus =
      rows.first(where: { $0.text("status") != "high" })?.int("id") ?? rows.first?.int("id") ?? 0
    pattern = UserDefaults.standard.string(forKey: "pattern") ?? defaultPattern
    if !history, let draft = drafts[planPath] { draft.restore(self) }
    page = .review
  }
  func runQueue(background: Bool = false) {
    guard !active, !running, !jobs.isEmpty else { return }
    running = true
    if !background { page = .queue }
    Task {
      defer { running = false }
      while running, let current = jobs.first {
        do {
          note("Scanning \(current.title) • Season \(current.season)")
          let result = try await call("scan", current.request)
          fresh.insert(result.text("path"))
          completed.insert(
            FinishedScan(
              job: current, path: result.text("path"), count: result.obj("plan").list("rows").count),
            at: 0)
          jobs.removeFirst()
          if jobs.isEmpty && !background && page == .queue { display(result) }
          note("Completed \(current.title) • Season \(current.season) • Saved in History")
          notify("\(current.title) • Season \(current.season) ready to review")
          if jobs.isEmpty { break }
        } catch {
          note(error.localizedDescription)
          if !cancelling { self.error = error.localizedDescription }
          break
        }
      }
    }
  }
  func notify(_ message: String) {
    guard UserDefaults.standard.bool(forKey: "notify") else { return }
    let content = UNMutableNotificationContent()
    content.title = "Episode Matcher"
    content.body = message
    UNUserNotificationCenter.current().add(
      .init(identifier: UUID().uuidString, content: content, trigger: nil))
  }
  func pollWatches() async {
    guard !watching, !active, !running, jobs.isEmpty, !confirm else { return }
    watching = true
    defer { watching = false }
    for watch in watches {
      guard !active, !running, jobs.isEmpty else { return }
      do {
        let result = try await call("watch", watch.request, silent: true)
        guard let i = watches.firstIndex(where: { $0.id == watch.id }),
          let files = result["files"] as? [String: String]
        else { continue }
        let completed = Set(watch.observed.values)
        let ready = files.keys.filter {
          files[$0] == seen[watch.id]?[$0] && !completed.contains(files[$0] ?? "")
        }
        seen[watch.id] = files
        guard !ready.isEmpty else { continue }
        var task = watch
        task.files = ready.sorted()
        task.id = UUID()
        task.observed = [:]
        jobs.append(task)
        for file in ready { watches[i].observed[file] = files[file] }
        runQueue(background: true)
      } catch { note("Watch unavailable: " + error.localizedDescription) }
    }
  }
  func refreshHistory() {
    perform("history") { self.history = $0.list("history") }
  }
  func reviewChanges(undo: String = "", path: String = "") {
    let q: JSON = [
      "plan": path.isEmpty ? planPath : path, "selection": assigned, "verified": verified,
      "pattern": pattern, "sidecars": sidecars, "dvd": dvd, "undo": undo,
    ]
    perform("preview", q) { result in
      self.preview = result
      self.pending = q
      self.pending["digest"] = result.text("digest")
      self.confirm = true
    }
  }
  func execute() {
    let request = pending
    confirm = false
    fresh.remove(request.text("plan"))
    drafts[request.text("plan")] = nil
    if request.text("plan") == planPath {
      historical = true
      assigned = [:]
      verified = [:]
      skipped = []
    }
    UserDefaults.standard.set(pattern, forKey: "pattern")
    perform("apply", request) { result in
      self.journal = result.text("journal")
      self.note("Finished. Journal saved at " + self.journal)
      self.info = "Changes complete. Review the journal in History."
      if self.page == .history { self.refreshHistory() } else { self.page = .history }
    }
  }
}
