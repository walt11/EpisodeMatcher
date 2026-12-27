import SwiftUI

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
    let original = window.frame
    defer { window.setFrame(original, display: true) }
    for width in [970, 1230] {
      window.setContentSize(NSSize(width: width, height: 650))
      for page in Page.allCases {
        try await click(page.rawValue, edge: width == 1230)
        guard s.page == page else {
          throw RunError("Click failed for " + page.rawValue + " from " + s.page.rawValue)
        }
      }
      print("All six sidebar destinations passed at width", width)
    }
    s.settingsTab = 2
    try await click("Settings", edge: false)
    guard s.settingsTab == 0,
      let settings = NSApp.windows.first(where: { $0 !== window && $0.isVisible && $0.canBecomeKey }
      )
    else { throw RunError("Settings did not open") }
    settings.close()
    print("Sidebar Settings passed")
  }
}
