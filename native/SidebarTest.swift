import AVFoundation
import SwiftUI

// Inspect only the player mounted by --native-test, without retaining it after close.
struct PlaybackProbe: NSViewRepresentable {
  let player: AVPlayer
  final class Marker: NSView { weak var player: AVPlayer? }
  func makeNSView(context: Context) -> Marker { Marker() }
  func updateNSView(_ view: Marker, context: Context) {
    view.player = player
    view.identifier = NSUserInterfaceItemIdentifier("sidebar.Player")
  }
}

// Locate the actual row inside the app's own window without screen or accessibility permissions.
struct SidebarProbe: NSViewRepresentable {
  let name: String
  func makeNSView(context: Context) -> NSView { NSView() }
  func updateNSView(_ view: NSView, context: Context) {
    view.identifier = NSUserInterfaceItemIdentifier("sidebar." + name)
  }
}

extension EpisodeMatcher {
  @MainActor func testSidebar(_ s: Store) async throws {
    func find(_ name: String, in view: NSView) -> NSView? {
      if view.identifier?.rawValue == "sidebar." + name { return view }
      for child in view.subviews {
        if let match = find(name, in: child) { return match }
      }
      return nil
    }
    guard let window = NSApp.windows.first(where: { $0.isVisible && $0.frame.width > 900 }),
      let root = window.contentView
    else { throw RunError("Missing workspace window") }
    window.makeKeyAndOrderFront(nil)
    func click(_ name: String, edge: Bool, sheet: NSWindow? = nil) async throws {
      let window = sheet ?? window
      try await Task.sleep(for: .milliseconds(350))
      guard let row = find(name, in: sheet?.contentView ?? root), !row.bounds.isEmpty else {
        throw RunError("Missing sidebar row " + name)
      }
      let location = row.convert(
        NSPoint(x: edge ? row.bounds.maxX - 10 : row.bounds.midX, y: row.bounds.midY), to: nil)
      func event(_ type: NSEvent.EventType) -> NSEvent {
        NSEvent.mouseEvent(
          with: type, location: location, modifierFlags: [],
          timestamp: ProcessInfo.processInfo.systemUptime, windowNumber: window.windowNumber,
          context: nil, eventNumber: 0, clickCount: 1, pressure: 1)!
      }
      let down = event(.leftMouseDown)
      NSApp.postEvent(event(.leftMouseUp), atStart: true)
      window.sendEvent(down)
      try await Task.sleep(for: .milliseconds(300))
    }
    func waitForPlayback(replacing old: AVPlayer? = nil) async throws -> AVPlayer {
      for _ in 0..<100 {
        if let marker = find("Player", in: root) as? PlaybackProbe.Marker,
          let player = marker.player, player !== old
        {
          if player.currentItem?.status == .failed {
            throw RunError("AVPlayer failed to decode the preview")
          }
          if player.currentItem?.status == .readyToPlay && player.currentTime().seconds > 0.1 {
            return player
          }
        }
        try await Task.sleep(for: .milliseconds(100))
      }
      throw RunError("Preview did not advance")
    }
    try await click("Play", edge: false)
    let first = try await waitForPlayback()
    try await click("MatchTime", edge: false)
    _ = try await waitForPlayback(replacing: first)
    try await click("ToggleClip", edge: false)
    guard find("Player", in: root) == nil else { throw RunError("Preview did not close") }
    try await click("ToggleClip", edge: false)
    _ = try await waitForPlayback()
    s.focus = 1
    try await Task.sleep(for: .milliseconds(400))
    guard find("Player", in: root) == nil else { throw RunError("Previous player still mounted") }
    try await click("Play", edge: false)
    for _ in 0..<60 {
      if find("PreviewError", in: root) != nil { break }
      try await Task.sleep(for: .milliseconds(100))
    }
    guard find("PreviewError", in: root) != nil else {
      throw RunError("Missing file did not show an error")
    }
    s.focus = 2
    print("Preview playback, match seek, close, reopen, row change and missing file passed")
    s.clearSource()
    s.job.importOld = true
    s.choose(["name":"Coastal Stories","id":174,"maze":true])
    guard s.job.variants == 1 && !s.job.importOld else { throw RunError("TVmaze defaults") }
    s.job.season = 6
    let parts: [JSON] = (1...2).map { (part:Int) -> JSON in
      [
        "code": "S06E0" + String(part), "title": "London (Part " + String(part) + ")",
        "air_date": "2025-09-26", "runtime": 22, "part": part, "episode": part, "related": [1, 2],
        "overview": part == 1
          ? "The crew reaches London to track down the missing radio operator."
          : "A new clue takes the team to the river for the final stage of their search.",
      ]
    }
    s.guideFixture = ["metadata": ["episodes": parts]]
    let entries: [JSON] = (0...2).map { (i:Int) -> JSON in
      let name = i == 0 ? "London" : "London Part " + String(i)
      return [
        "id": 100 + i, "episode": String(max(1, i)), "title": name,
        "part": i == 0 ? "Part unspecified" : "Part " + String(i), "file": name + ".srt",
        "release": "Coastal Stories",
      ]
    }
    s.listingFixture = ["entries": entries]
    let original = window.frame
    defer { window.setFrame(original, display: true) }
    for width in [970, 1230] {
      window.setContentSize(NSSize(width: width, height: 650))
      for page in Page.allCases {
        try await click(page.rawValue, edge: width == 1230)
        if page == .scan {
          // Wait for the debounced guide load and SwiftUI layout on slower launches.
          for _ in 0..<50 {
            if find("Compare-S06E02", in: root) != nil { break }
            try await Task.sleep(for: .milliseconds(100))
          }
          guard find("Compare-S06E02", in: root) != nil else {
            throw RunError("Season details did not load")
          }
          if width == 970 { try await capture("Guide") }
          try await click("Providers", edge: false)
          guard let guides = window.attachedSheet else { throw RunError("No guides sheet") }
          try await click("CloseProviders", edge: false, sheet: guides)
          try await click("Compare-S06E01", edge: false)
          guard let sheet = window.attachedSheet else { throw RunError("No comparison sheet") }
          if width == 970 {
            try await click("Select-100", edge: false, sheet: sheet)
            guard (s.job.request["choices"] as? [String:Int])?["1"] == 100 else { throw RunError("Manual selection failed") }
            var other = s.job
            other.season += 1
            guard other.selections.isEmpty else { throw RunError("Selection leaked into another season") }
            s.job.selectSubtitle(nil,for:1)
          } else {
            try await click("CloseComparison", edge: false, sheet: sheet)
          }
          print("Season guide and subtitle comparison passed")
        }
        if page == .review {
          try await click("Grid", edge: false)
          try await Task.sleep(for: .milliseconds(250))
          guard find("Evidence", in: root) != nil else {
            throw RunError("Season grid did not open")
          }
          try await capture("SeasonGrid")
          try await click("Evidence", edge: false)
        }
        if page == .dashboard { try await capture("Overview") }
        guard s.page == page else {
          throw RunError("Click failed for " + page.rawValue + " from " + s.page.rawValue)
        }
      }
      print("All sidebar destinations passed at width", width)
    }
    s.settingsTab = 2
    try await click("Settings", edge: false)
    guard s.settingsTab == 0,
      let settings = NSApp.windows.first(where: { $0 !== window && $0.isVisible && $0.canBecomeKey }
      )
    else { throw RunError("Settings did not open") }
    for tab in [2, 3, 4, 0] {
      s.settingsTab = tab
      try await Task.sleep(for: .milliseconds(250))
      guard settings.isVisible else { throw RunError("Settings closed during tab switching") }
    }
    settings.close()
    print("Sidebar Settings passed")
  }
}

extension EpisodeMatcher {
  @MainActor func testPersistence(_ s: Store, folder: URL) throws {
    let store = Store()
    let file = folder.appendingPathComponent("drafts.json")
    let key = folder.appendingPathComponent("Title_02.mkv").path
    store.testReviewsURL = file
    store.fresh.insert(key)
    store.display(["path": key, "plan": s.plan])
    store.omit(1)
    store.select(store.rows[1], number: 2, confirmed: true)
    let restored = Store()
    restored.testReviewsURL = file
    restored.restoreReviews()
    restored.display(["path": key, "plan": s.plan])
    guard restored.skipped.contains(1), restored.verified["2"] == 2 else {
      throw RunError("Draft restart failed")
    }
    // Simulate a completed rename, relaunch, a partially offline share and reconnect.
    restored.transfer = true
    restored.sidecars = true
    restored.pattern = "{code}"
    restored.dvd = "2,1,3,4"
    restored.persistReview()
    restored.fresh.remove(key)
    restored.saveReviews()
    let reopened = Store()
    reopened.testReviewsURL = file
    reopened.restoreReviews()
    var reply: JSON = [
      "path": key, "plan": s.plan, "reloadID": "saved",
      "locations": ["1": ["source": "/example/1.mkv"], "3": ["source": "/example/3.mkv"]],
      "excluded": ["2.mkv"],
    ]
    reopened.display(reply)
    guard !reopened.historical, reopened.rows.count == 2, reopened.verified["2"] == nil,
      reopened.unavailableIDs == ["2"], reopened.skipped.contains(1), reopened.fresh.contains(key)
    else { throw RunError("Partial reload failed") }
    reply["locations"] = [
      "1": ["source": "/example/1.mkv"], "2": ["source": "/example/renamed.mkv"],
      "3": ["source": "/example/3.mkv"],
    ]
    reply["excluded"] = [String]()
    reopened.display(reply)
    guard reopened.verified["2"] == 2, reopened.assigned["2"] == 2,
      reopened.rows[1].text("source") == "/example/renamed.mkv", reopened.sidecars,
      reopened.transfer, reopened.pattern == "{code}", reopened.dvd == "2,1,3,4"
    else { throw RunError("Lost review choices after reloading history") }
    print("History reload, disconnected rows, verified assignments and naming settings passed")
    var changed = s.plan
    changed["reference_count"] = 0
    restored.display(["path": key, "plan": changed])
    guard restored.verified.isEmpty else {
      throw RunError("Draft restored against changed results")
    }
    restored.note("PRIVATE_SENTINEL")
    restored.query = "PRIVATE_SENTINEL"
    let data = try JSONSerialization.data(withJSONObject: restored.diagnostics)
    guard !String(decoding: data, as: UTF8.self).contains("PRIVATE_SENTINEL") else {
      throw RunError("Diagnostic disclosure")
    }
    var old = Job()
    old.title = "Legacy queue"
    let encoded = try JSONEncoder().encode(old)
    let migrated = try JSONDecoder().decode(Job.self, from: encoded)
    guard migrated.id == old.id, migrated.attempts == nil else {
      throw RunError("Queue upgrade failed")
    }
    let mixed: [JSON] = [10, 2, 1, 2].enumerated().map { index, episode in
      ["id": index + 1, "candidates": [["episode": episode]]]
    }
    restored.plan = ["rows": mixed + [["id": 5]]]
    restored.assigned = [:]
    restored.skipped = []
    guard restored.reviewOrder.map({ $0.int("id") }) == [3, 2, 4, 1, 5] else {
      throw RunError("Numeric or duplicate episode order failed")
    }
    restored.nextUndecided(after: 3)
    guard restored.focus == 2 else { throw RunError("Next review ignored episode order") }
    restored.nextUndecided(after: 5)
    guard restored.focus == 3 else { throw RunError("Review wrap failed") }
    restored.assigned = ["1": 0]
    guard restored.reviewOrder.first?.int("id") == 1, restored.rows.first?.int("id") == 1 else {
      throw RunError("Manual episode override failed")
    }
    let actions: [JSON] = [["row": 1], ["row": 2], ["row": 2, "sidecar": true]]
    let selected = ["1": 10, "2": 2]
    let preview = previewOrder(actions, assignments: selected, dvd: "+10")
    guard preview.map({ $0.int("row") }) == [2,2,1], preview[1]["sidecar"] as? Bool == true,
      previewOrder(actions, assignments: selected, dvd: "10,2").first?.int("row") == 1,
      MediaFile(id: "Z.s06e2.mkv", bytes: 1).episodeOrder < MediaFile(id: "A.S06E10.mkv", bytes: 1).episodeOrder,
      MediaFile(id: "title_01.mkv", bytes: 1).episodeOrder == Int.max
    else { throw RunError("Episode preview or file order failed") }
    print("Numeric episode order, navigation, assignments, sidecars and disc order passed")
    print("Persistent review, invalidation, legacy queue and diagnostics passed")
  }

  @MainActor func testQueue(_ temp: URL) async throws {
    let store = Store()
    var job = Job()
    job.showID = 1
    job.folder = temp.appendingPathComponent("unavailable").path
    var other = job
    other.id = UUID()
    store.jobs = [job, other]
    store.runQueue()
    for _ in 0..<200 {
      if !store.running { break }
      try await Task.sleep(for: .milliseconds(100))
    }
    guard store.jobs.count == 2,
      store.jobs.allSatisfy({ $0.failure != nil && $0.retryAfter != nil })
    else { throw RunError("Failed job blocked subsequent job") }
    print("Independent queue failures and volume retries passed")
  }
}
