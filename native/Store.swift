import AppKit
import Combine
import CryptoKit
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
  var maze: Bool?
  var subtitleChoices: [String:Int]?
  var choiceScope: String { "\(maze == true ? "maze" : "tmdb")-\(showID)-\(season)-" }
  var selections: [String:Int] {
    var result = [String:Int]()
    for (key, file) in subtitleChoices ?? [:] where key.hasPrefix(choiceScope) {
      result[String(key.dropFirst(choiceScope.count))] = file
    }
    return result
  }
  mutating func selectSubtitle(_ file: Int?, for episode: Int) {
    var values = subtitleChoices ?? [:]
    values[choiceScope + String(episode)] = file
    subtitleChoices = values
  }
  var originWatch: UUID?
  var failure: String?
  var attempts: Int?
  var retryAfter: Date?
  var observed = [String: String]()
  var request: JSON {
    var result =
      (try? JSONSerialization.jsonObject(with: JSONEncoder().encode(self)) as? JSON) ?? [:]
    for key in ["observed", "originWatch", "failure", "attempts", "retryAfter"] {
      result.removeValue(forKey: key)
    }
    result.removeValue(forKey: "subtitleChoices")
    if variants > 0 { result["choices"] = selections }
    if maze == true { result["importOld"] = false }
    return result
  }
}
enum Page: String, CaseIterable {
  case dashboard = "Overview"
  case scan = "Set Up Scan"
  case review = "Review Matches"
  case queue = "Scan Queue"
  case history = "Scan History"
  case watch = "Watched Folders"
  case log = "Activity"
  var icon: String {
    switch self {
    case .dashboard: "rectangle.grid.2x2"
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
  @Published var welcome = false
  @Published var volumeState = [String: String]()
  @Published var lookupStatus = "Not checked"
  @Published var scanStart: Date?
  @Published var quickLook: URL?
  var operationCounts = [String: Int](), failureCounts = [String: Int]()
  @Published var job = Job()
  var guideFixture = JSON(), listingFixture = JSON()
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
  @Published var transfer = false
  @Published var recoveryOpen = false
  var planSignature = ""
  var reloadID = ""
  var unavailableIDs = Set<String>()
  var excludedFiles = [String]()
  @Published var reloadNotice = ""
  var testReviewsURL: URL?
  var testing: Bool { CommandLine.arguments.contains("--native-test") }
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
  @Published var favorites = UserDefaults.standard.stringArray(forKey: "savedFolders") ?? [] {
    didSet { if !testing { UserDefaults.standard.set(favorites, forKey: "savedFolders") } }
  }
  @Published var dismissedJournals = Set(UserDefaults.standard.stringArray(forKey: "handled") ?? [])
  {
    didSet {
      if !testing { UserDefaults.standard.set(Array(dismissedJournals), forKey: "handled") }
    }
  }
  var powerPaused = false
  var stableSince = [UUID: [String: Date]]()
  private var seen = [UUID: [String: String]]()
  var active: Bool { !busy.isEmpty }
  var meta: JSON { plan.obj("metadata") }
  var rows: [JSON] { plan.list("rows") }
  var episodes: [JSON] { meta.list("episodes").sorted { $0.int("episode") < $1.int("episode") } }
  var focused: JSON { rows.first { $0.int("id") == focus } ?? [:] }
  var missing: [Int] { episodes.map { $0.int("episode") }.filter { !assigned.values.contains($0) } }
  var scoreCount: Int { rows.filter { $0.text("status") == "high" }.count }
  var isScan: Bool { busy == "scan" }
  var canCancel: Bool { ["scan", "download", "search", "season", "listings", "providers", "reload"].contains(busy) }
  func save(_ jobs: [Job], _ key: String) {
    guard !testing else { return }
    do { UserDefaults.standard.set(try JSONEncoder().encode(jobs), forKey: key) } catch {
      self.error = "Could not save " + key
    }
  }
  func load(_ key: String) -> [Job] {
    guard let data = UserDefaults.standard.data(forKey: key) else { return [] }
    do { return try JSONDecoder().decode([Job].self, from: data) } catch {
      UserDefaults.standard.set(data, forKey: key + ".backup")
      self.error = "Could not load " + key + ". A backup was preserved."
      return []
    }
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
    restoreReviews()
    welcome =
      !UserDefaults.standard.bool(forKey: "introduced") && fresh.isEmpty && load("queue").isEmpty
    jobs = load("queue")
    watches = load("watches")
    pattern = UserDefaults.standard.string(forKey: "pattern") ?? defaultPattern
    if !jobs.isEmpty {
      page = .queue
      status = "Previous queue restored. Resume when ready."
    }
    Task {
      if !active, let result = try? await call("history", silent: true) {
        history = result.list("history")
        if unfinished.contains(where: { !dismissedJournals.contains($0.1) }) {
          welcome = false
          recoveryOpen = true
        }
      }
      while !Task.isCancelled {
        for _ in 0..<6 {
          try? await Task.sleep(for: .seconds(5))
          automationTick()
        }
        if !testing && batteryHold { continue }
        if !active && !running && !confirm
          && jobs.contains(where: { ($0.retryAfter ?? .distantFuture) <= Date() })
        {
          runQueue(background: true, retriesOnly: true)
        }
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
    operationCounts[op, default: 0] += 1
    var success = false
    defer { if !success { failureCounts[op, default: 0] += 1 } }
    var q = payload
    q["op"] = op
    let bytes = try JSONSerialization.data(withJSONObject: q)
    let p = Process()
    let input = Pipe()
    let output = Pipe()
    p.executableURL = worker
    p.arguments = ["--desktop"]
    var env = ProcessInfo.processInfo.environment
    env["EM_DESKTOP"] = "1"
    env["EM_THREADS"] = String(max(1, UserDefaults.standard.object(forKey: "threads") as? Int ?? 4))
    env["EM_PROBES"] = String(UserDefaults.standard.object(forKey: "probes") as? Int ?? 2)
    p.environment = env
    let activity =
      op == "scan" && UserDefaults.standard.bool(forKey: "awake")
      ? ProcessInfo.processInfo.beginActivity(
        options: .idleSystemSleepDisabled, reason: "Scanning videos") : nil
    defer { if let activity { ProcessInfo.processInfo.endActivity(activity) } }
    p.standardInput = input
    p.standardOutput = output
    p.standardError = FileHandle.nullDevice
    if op == "scan" { scanStart = Date() }
    busy = op
    EMBusy(1)
    process = p
    progress = 0
    cancelling = false
    if !silent {
      note(
        [
          "reload": "Checking saved videos…", "scan": "Scanning season…", "season": "Loading season details…",
          "providers": "Comparing episode guides…", "listings": "Searching OpenSubtitles…", "search": "Finding series…",
          "apply": "Updating filenames…",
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
    success = true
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
    powerPaused = false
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
        let found = try await call("search", ["query": term, "maze": job.maze == true])
        guard query.trimmingCharacters(in: .whitespacesAndNewlines) == term else { return }
        lookupStatus = (job.maze == true ? "TVmaze" : "TMDB") + " available"
        shows = found.list("shows")
        if shows.count == 1 {
          choose(shows[0])
        } else if shows.isEmpty {
          searchIssue = "No series found. Try a shorter title or add a year."
        }
      } catch {
        if !cancelling {
          lookupStatus = "Lookup failed"
          searchIssue = error.localizedDescription
          note(searchIssue)
        }
      }
    }
  }
  func choose(_ show: JSON) {
    job.maze = show["maze"] as? Bool
    if job.maze == true {
      job.importOld = false
    }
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
          && ($0.maze == true) == (next.maze == true) && $0.selections == next.selections
          && $0.variants == next.variants && Set($0.files) == Set(next.files)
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
    planSignature = Self.signature(plan)
    reloadID = result.text("reloadID")
    unavailableIDs = []
    excludedFiles = result["excluded"] as? [String] ?? []
    reloadNotice = ""
    if !reloadID.isEmpty {
      fresh.insert(planPath)
      let locations = result.obj("locations")
      let available: [JSON] = rows.compactMap { original in
        let id = String(original.int("id"))
        let location = locations.obj(id)
        guard !location.isEmpty else {
          unavailableIDs.insert(id)
          return nil
        }
        var row = original.merging(location) { _, new in new }
        if original.text("source") != location.text("source") && drafts[planPath]?.signature != planSignature {
          row["status"] = "review"
          row["confidence"] = "Check previous rename"
          row["reason"] = "Previously renamed without a saved draft. Verify the episode before changing this filename."
        }
        return row
      }
      plan["rows"] = available
      let restored = drafts[planPath]?.signature == planSignature
      reloadNotice = restored ? "Saved choices restored" : "Saved matches loaded · Review suggestions before renaming"
      if !unavailableIDs.isEmpty {
        reloadNotice += " · \(unavailableIDs.count) excluded"
      }
    }
    transfer = false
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
      reviewOrder.first(where: { $0.text("status") != "high" })?.int("id") ?? reviewOrder.first?.int("id") ?? 0
    pattern = UserDefaults.standard.string(forKey: "pattern") ?? defaultPattern
    if !history, let draft = drafts[planPath] { draft.restore(self) }
    if !reloadID.isEmpty {
      assigned = assigned.filter { !unavailableIDs.contains($0.key) }
      verified = verified.filter { !unavailableIDs.contains($0.key) }
      skipped = skipped.filter { !unavailableIDs.contains(String($0)) }
      if focused.isEmpty { focus = reviewOrder.first?.int("id") ?? 0 }
    }
    page = .review
    persistReview()
  }
  func runQueue(background: Bool = false, retriesOnly: Bool = false) {
    guard !active, !running, !jobs.isEmpty else { return }
    if !testing && batteryHold {
      if !background {
        info = "Waiting for external power. The queue will resume when connected."
        for i in jobs.indices { jobs[i].retryAfter = Date() }
      }
      return
    }
    running = true
    if !background { page = .queue }
    Task {
      defer { running = false }
      var tried = Set<UUID>()
      while running,
        let i = jobs.firstIndex(where: {
          !tried.contains($0.id) && (!retriesOnly || ($0.retryAfter ?? .distantFuture) <= Date())
        })
      {
        let current = jobs[i]
        tried.insert(current.id)
        if i != 0 {
          var reordered = jobs
          reordered.insert(reordered.remove(at: i), at: 0)
          jobs = reordered
        }
        do {
          note("Scanning \(current.title) • Season \(current.season)")
          var request = current.request
          if let override = UserDefaults.standard.string(forKey: "scanProcessor"),
            ["mps", "cpu"].contains(override)
          {
            request["device"] = override
          }
          let result = try await call("scan", request)
          fresh.insert(result.text("path"))
          completed.insert(
            FinishedScan(
              job: current, path: result.text("path"), count: result.obj("plan").list("rows").count),
            at: 0)
          if let watch = current.originWatch,
            let slot = watches.firstIndex(where: { $0.id == watch })
          {
            let done = result.obj("plan").list("rows").filter {
              $0["inspected"] as? Bool == true
            }
            for row in done {
              let path = row.text("source")
              watches[slot].observed[path] = current.observed[path]
            }
          }
          if current.originWatch != nil {
            let failedPaths = result.obj("plan").list("rows").filter {
              $0["inspected"] as? Bool != true
            }.map { $0.text("source") }
            if !failedPaths.isEmpty {
              var failed = current
              failed.id = UUID()
              failed.files = failedPaths
              failed.failure = "Incomplete inspection. Verify the rip, then run the queue again."
              failed.retryAfter = nil
              tried.insert(failed.id)
              jobs.append(failed)
            }
          }
          jobs.removeAll { $0.id == current.id }
          saveReviews()
          if jobs.isEmpty && !background && page == .queue { display(result) }
          note("Completed \(current.title) • Season \(current.season) • Saved in History")
          notify("\(current.title) • Season \(current.season) ready to review")
          if jobs.isEmpty { break }
        } catch {
          note(error.localizedDescription)
          if cancelling {
            if let index = jobs.firstIndex(where: { $0.id == current.id }) {
              jobs[index].retryAfter = nil
            }
            break
          }
          if let slot = jobs.firstIndex(where: { $0.id == current.id }) {
            var failed = current
            failed.failure = error.localizedDescription
            let count = (current.attempts ?? 0) + 1
            failed.attempts = count
            let offline =
              !FileManager.default.fileExists(atPath: current.folder)
              || (!current.output.isEmpty
                && !FileManager.default.fileExists(atPath: current.output))
            failed.retryAfter =
              offline
              ? Date().addingTimeInterval(60)
              : count < 3 && Self.transient(error.localizedDescription)
                ? Date().addingTimeInterval(Double(count * 60)) : nil
            jobs[slot] = failed
            notify(current.title + " needs attention in Scan Queue")
          }
        }
      }
    }
  }
  func notify(_ message: String) {
    guard !testing, UserDefaults.standard.bool(forKey: "notify") else { return }
    let content = UNMutableNotificationContent()
    content.title = "Episode Matcher"
    content.body = message
    UNUserNotificationCenter.current().add(
      .init(identifier: UUID().uuidString, content: content, trigger: nil))
  }
  func pollWatches() async {
    guard !watching, !active, !running, jobs.allSatisfy({ $0.failure != nil }), !confirm else {
      return
    }
    let defaults = UserDefaults.standard
    if defaults.object(forKey: "waitForRip") as? Bool ?? true,
      NSWorkspace.shared.runningApplications.contains(where: {
        $0.localizedName?.lowercased().contains("makemkv") == true
      })
    {
      seen.removeAll()
      stableSince.removeAll()
      return
    }
    watching = true
    defer { watching = false }
    for watch in watches {
      guard !active, !running, jobs.allSatisfy({ $0.failure != nil }) else { return }
      do {
        let result = try await call("watch", watch.request, silent: true)
        guard let i = watches.firstIndex(where: { $0.id == watch.id }),
          let files = result["files"] as? [String: String]
        else { continue }
        volumeState[watch.folder] = "Connected"
        let pending = Set(jobs.flatMap(\.files))
        let completed = Set(watch.observed.values)
        let now = Date()
        var stable = stableSince[watch.id] ?? [:]
        for (path, value) in files where seen[watch.id]?[path] != value { stable[path] = now }
        stableSince[watch.id] = stable.filter { files[$0.key] != nil }
        let wait = Double(defaults.object(forKey: "settle") as? Int ?? 120)
        let ready = files.keys.filter {
          now.timeIntervalSince(stable[$0] ?? now) >= wait && !pending.contains($0)
            && files[$0] == seen[watch.id]?[$0] && !completed.contains(files[$0] ?? "")
        }
        seen[watch.id] = files
        guard !ready.isEmpty else { continue }
        var task = watch
        task.files = ready.sorted()
        task.id = UUID()
        task.originWatch = watches[i].id
        task.observed = files.filter { ready.contains($0.key) }
        task.retryAfter = Date()
        jobs.append(task)
        runQueue(background: true, retriesOnly: true)
      } catch {
        seen[watch.id] = nil
        stableSince[watch.id] = nil
        volumeState[watch.folder] = "Unavailable"
        note("Watch unavailable: " + error.localizedDescription)
      }
    }
  }
  func refreshHistory() {
    perform("history") { self.history = $0.list("history") }
  }
  func reviewChanges(undo: String = "", path: String = "", recover: Bool = false) {
    let q: JSON = [
      "plan": path.isEmpty ? planPath : path, "selection": assigned, "verified": verified,
      "recover": recover, "transfer": transfer, "pattern": pattern, "sidecars": sidecars,
      "dvd": dvd, "undo": undo, "reloadID": undo.isEmpty ? reloadID : "",
    ]
    perform("preview", q) { result in
      if result["noChanges"] as? Bool == true {
        self.info = "All included files already have the requested names. No changes needed."
        return
      }
      Task {
        self.preview = undo.isEmpty ? await self.compareLibrary(result) : result
        self.pending = q
        self.pending["digest"] = result.text("digest")
        self.confirm = true
      }
    }
  }
  func execute() {
    guard confirm, !active else { return }
    let request = pending
    confirm = false
    persistReview()
    perform("apply", request) { [self] result in
      fresh.remove(request.text("plan"))
      if request["recover"] as? Bool == true { dismissedJournals.insert(request.text("undo")) }
      if request.text("plan") == planPath {
        historical = true
        assigned = [:]
        verified = [:]
        skipped = []
      }
      UserDefaults.standard.set(pattern, forKey: "pattern")
      saveReviews()
      self.journal = result.text("journal")
      self.note("Finished. Journal saved at " + self.journal)
      self.info = "Changes complete. Review the journal in History."
      if UserDefaults.standard.bool(forKey: "refreshServer"), !testing {
        Task {
          do {
            _ = try await call("refreshServer", server)
            note("Server refresh requested.")
          } catch {
            note("File changes completed. Server refresh failed.")
            info = "File changes completed. Refresh the media server manually."
          }
          refreshHistory()
        }
      } else if self.page == .history {
        self.refreshHistory()
      } else {
        self.page = .history
      }
    }
  }
}
