import SwiftUI
import UniformTypeIdentifiers

// Use the same physical path as the worker, including /private/var on macOS.
func physicalDirectory(_ url: URL) -> URL {
  guard let resolved = realpath(url.path, nil) else { return url }
  defer { free(resolved) }
  return URL(fileURLWithPath: String(cString: resolved), isDirectory: true)
}

struct MediaFile: Identifiable, Sendable {
  let id: String
  let bytes: Int64
  var name: String { fileName(id) }
  var size: String { ByteCountFormatter.string(fromByteCount: bytes, countStyle: .file) }

  private static let episodeCode = try! NSRegularExpression(
    pattern: #"(?i)S([0-9]{1,3})[ ._-]*E([0-9]{1,4})(?![0-9])"#)
  var episodeOrder: Int {
    let text = name as NSString
    guard let match = Self.episodeCode.firstMatch(
      in: text as String, range: NSRange(location: 0, length: text.length)),
      let season = Int(text.substring(with: match.range(at: 1))),
      let episode = Int(text.substring(with: match.range(at: 2))) else { return .max }
    return season * 10000 + episode
  }

  static func list(_ folder: String, recursive: Bool, files: [String]) throws -> [MediaFile] {
    let base = URL(fileURLWithPath: folder)
    let keys: Set<URLResourceKey> = [.isSymbolicLinkKey, .isRegularFileKey, .fileSizeKey]
    let filter = Set(files)
    var items = [MediaFile]()
    var failure: Error?
    guard
      let iterator = FileManager.default.enumerator(
        at: base, includingPropertiesForKeys: Array(keys),
        options: recursive ? [] : [.skipsSubdirectoryDescendants],
        errorHandler: { _, error in
          failure = error
          return false
        })
    else { throw RunError("Cannot open the folder. Check the disk or network connection.") }
    for case let url as URL in iterator {
      try Task.checkCancellation()
      guard url.pathExtension.lowercased() == "mkv" else { continue }
      let path = url.path
      guard filter.isEmpty || filter.contains(path) else { continue }
      let values = try url.resourceValues(forKeys: keys)
      guard values.isRegularFile == true, values.isSymbolicLink != true else { continue }
      items.append(MediaFile(id: path, bytes: Int64(values.fileSize ?? 0)))
    }
    if let failure { throw failure }
    if !filter.isEmpty && filter.count != items.count {
      throw RunError("Some selected videos are unavailable. Choose the files again.")
    }
    return items.map { ($0.episodeOrder, $0) }.sorted {
      if $0.0 != $1.0 { return $0.0 < $1.0 }
      return $0.1.id.localizedStandardCompare($1.1.id) == .orderedAscending
    }.map { $0.1 }
  }
}

struct FinishedScan: Identifiable {
  let job: Job, path: String, count: Int
  var id: String { path }
}
struct ReviewDraft: Codable {
  let assigned, verified: [String: Int]
  let skipped: Set<Int>
  let focus: Int
  let pattern, dvd: String
  let sidecars, transfer: Bool
  let signature: String
  @MainActor init(store s: Store) {
    signature = s.planSignature
    transfer = s.transfer
    // Keep choices for disconnected files until they can be verified again.
    let prior = s.drafts[s.planPath]
    let absent = prior?.signature == signature ? s.unavailableIDs : []
    assigned = s.assigned.merging(prior?.assigned.filter { absent.contains($0.key) } ?? [:]) { a, _ in a }
    verified = s.verified.merging(prior?.verified.filter { absent.contains($0.key) } ?? [:]) { a, _ in a }
    skipped = s.skipped.union(prior?.skipped.filter { absent.contains(String($0)) } ?? [])
    focus = s.focus
    pattern = s.pattern
    dvd = s.dvd
    sidecars = s.sidecars
  }
  @MainActor func restore(_ s: Store) {
    guard signature == s.planSignature else { return }
    s.transfer = transfer
    s.assigned = assigned
    s.verified = verified
    s.skipped = skipped
    s.focus = focus
    s.pattern = pattern
    s.dvd = dvd
    s.sidecars = sidecars
  }
}
extension Store {
  var allFolder: Bool {
    job.files.isEmpty && inventory.count == included.count && !included.isEmpty
  }
  var nextStep: String {
    if indexing { return "Reading folder…" }
    if job.folder.isEmpty { return "Choose the videos for one season." }
    if !folderError.isEmpty { return "Choose an accessible folder with MKV files." }
    if included.isEmpty { return "Select at least one video." }
    if job.showID == 0 {
      return shows.isEmpty
        ? "Find a series to match these videos." : "Select the correct series from the results."
    }
    if !(0...999).contains(job.season) { return "Choose a season from 0 to 999." }
    return ""
  }
  var ready: Bool { nextStep.isEmpty }
  func clearSource() {
    indexID = UUID()
    indexTask?.cancel()
    indexing = false
    job.folder = ""
    job.files = []
    inventory = []
    included = []
    fileSelection = []
    folderError = ""
  }
  func startNewScan() {
    if !job.folder.isEmpty || !query.isEmpty { confirmReset = true } else { resetScan() }
  }
  func resetScan() {
    clearSource()
    job = Job()
    shows = []
    query = ""
    searchIssue = ""
    page = .scan
  }
  func index(keepExclusions: Bool = false) {
    let excluded = keepExclusions ? Set(inventory.map(\.id)).subtracting(included) : []
    let current = job
    indexTask?.cancel()
    let token = UUID()
    indexID = token
    indexing = true
    inventory = []
    included = []
    fileSelection = []
    folderError = ""
    indexTask = Task {
      let work = Task.detached(priority: .userInitiated) {
        try MediaFile.list(current.folder, recursive: current.recursive, files: current.files)
      }
      do {
        let found = try await withTaskCancellationHandler(
          operation: { try await work.value }, onCancel: { work.cancel() })
        guard token == indexID else { return }
        inventory = found
        included = Set(found.map(\.id)).subtracting(excluded)
        if found.isEmpty {
          folderError = "No MKV videos here. Try including subfolders or choose another folder."
        }
      } catch {
        guard token == indexID else { return }
        folderError = error.localizedDescription
      }
      indexing = false
    }
  }
  @discardableResult func accept(_ urls: [URL]) -> Bool {
    guard let first = urls.first, urls.allSatisfy({ $0.isFileURL }) else { return false }
    let base = first.deletingLastPathComponent()
    if urls.count == 1, (try? first.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true
    {
      job.folder = physicalDirectory(first).path
      job.files = []
    } else if urls.allSatisfy({
      $0.pathExtension.lowercased() == "mkv" && $0.deletingLastPathComponent().path == base.path
    }) {
      let resolved = physicalDirectory(base)
      job.folder = resolved.path
      job.files = urls.map { resolved.appendingPathComponent($0.lastPathComponent).path }
    } else {
      error = "Choose one folder or MKV videos from a single folder."
      return false
    }
    page = .scan
    index()
    return true
  }
  func browse(files: Bool = false) {
    let panel = NSOpenPanel()
    panel.canChooseFiles = files
    panel.canChooseDirectories = !files
    panel.allowsMultipleSelection = files
    if files { panel.allowedContentTypes = [UTType(filenameExtension: "mkv") ?? .movie] }
    panel.prompt = files ? "Add Videos" : "Use Folder"
    if panel.runModal() == .OK { accept(panel.urls) }
  }
  func setup(_ source: Job) {
    job = source
    query = source.title
    shows = []
    searchIssue = ""
    page = .scan
    index()
  }
  func rescan(_ path: String) {
    if fresh.contains(path), let old = completed.first(where: { $0.path == path }) {
      setup(old.job)
      return
    }
    perform("open", ["plan": path]) { result in
      let plan = result.obj("plan")
      let meta = plan.obj("metadata")
      var next = Job()
      next.title = meta.text("show")
      next.maze = meta.int("maze_id") > 0
      next.showID = next.maze == true ? meta.int("maze_id") : meta.int("tmdb_id")
      next.poster = meta.text("poster")
      next.season = meta.int("season")
      next.folder = plan.text("input")
      next.output = plan.text("output")
      self.setup(next)
    }
  }
  func openPlan(_ path: String) {
    perform("reload", ["plan": path]) { result in
      self.display(result)
    }
  }
  func viewSavedResults(_ path: String) {
    perform("open", ["plan": path]) { result in
      self.display(result, history: true)
    }
  }
  var conflicts: Set<Int> {
    Set(Dictionary(grouping: assigned.values, by: { $0 }).filter { $0.value.count > 1 }.keys)
  }
  func displayedEpisode(_ row: JSON) -> Int? {
    assigned[String(row.int("id"))] ?? (row.list("candidates").first?["episode"] as? Int)
  }
  var reviewOrder: [JSON] {
    rows.sorted { (displayedEpisode($0) ?? .max) < (displayedEpisode($1) ?? .max) }
  }
  var unresolved: [JSON] {
    rows.filter { assigned[String($0.int("id"))] == nil && !skipped.contains($0.int("id")) }
  }
  func nextUndecided(after id: Int) {
    let ids = reviewOrder.map { $0.int("id") }
    let start = (ids.firstIndex(of: id) ?? -1) + 1
    for candidate in ids[start...] + ids[..<start] where candidate != id {
      if assigned[String(candidate)] == nil && !skipped.contains(candidate) {
        focus = candidate
        return
      }
    }
  }
  func omit(_ id: Int) {
    assigned[String(id)] = nil
    verified[String(id)] = nil
    skipped.insert(id)
    persistReview()
  }
  func select(_ row: JSON, number: Int, confirmed: Bool) {
    let id = row.int("id")
    let key = String(id)
    guard !historical, episodes.contains(where: { $0.int("episode") == number }) else { return }
    let high =
      row.text("status") == "high" && row.list("candidates").first?.int("episode") == number
    guard high || confirmed else { return }
    assigned[key] = number
    verified[key] = confirmed ? number : nil
    skipped.remove(id)
    persistReview()
  }
}
