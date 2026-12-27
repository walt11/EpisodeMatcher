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
    func click(_ name: String, edge: Bool) async throws {
      try await Task.sleep(for: .milliseconds(350))
      guard let row = find(name, in: root), !row.bounds.isEmpty else {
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
    let original = window.frame
    defer { window.setFrame(original, display: true) }
    for width in [970, 1230] {
      window.setContentSize(NSSize(width: width, height: 650))
      for page in Page.allCases {
        try await click(page.rawValue, edge: width == 1230)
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
