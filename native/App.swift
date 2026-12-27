import SwiftUI
import UserNotifications

#if UI_CAPTURE
  import ScreenCaptureKit
#endif

final class Lifecycle: NSObject, NSApplicationDelegate {
  weak var store: Store?
  func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
    if let store, store.active {
      store.error = "Finish the current operation or stop scanning before quitting."
      return .terminateCancel
    }
    return .terminateNow
  }
  func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }
}

@main struct EpisodeMatcher: App {
  @NSApplicationDelegateAdaptor(Lifecycle.self) var delegate
  @StateObject var store = Store()
  @AppStorage("menu") var menu = false
  @AppStorage("primaryKey") var primaryKey = "r"
  var body: some Scene {
    Window("Episode Matcher", id: "main") {
      Workspace().environmentObject(store).onAppear {
        delegate.store = store
        store.start()
        if CommandLine.arguments.contains("--native-test") { Task { await smoke(store) } }
        if CommandLine.arguments.contains("--check-updates") {
          EMProbe()
          Task {
            for _ in 0..<450 {
              try? await Task.sleep(for: .milliseconds(100))
              if EMResult() != 0 { exit(EMResult() > 0 ? 0 : 1) }
            }
            exit(1)
          }
        }
      }
    }.defaultSize(width: 1250, height: 780)
      .commands {
        CommandGroup(after: .appInfo) {
          Button("Check for Updates…") { EMCheck() }.disabled(!store.updateReady || store.active)
          Toggle(
            "Automatically Check for Updates",
            isOn: Binding(
              get: { store.automatic },
              set: {
                store.automatic = $0
                EMSetAutomatic($0 ? 1 : 0)
              })
          ).disabled(!store.updateReady)
        }
        CommandGroup(replacing: .newItem) {
          Button("New Scan") { store.startNewScan() }.keyboardShortcut("n")
          Button("Open Folder…") { store.browse() }.keyboardShortcut("o")
          Button("Open Videos…") { store.browse(files: true) }.keyboardShortcut(
            "o", modifiers: [.command, .shift])
          Button("Scan History") { store.page = .history }.keyboardShortcut("y")
        }
        CommandMenu("Scan") {
          Button("Scan Season") { store.add("scan") }.keyboardShortcut(
            KeyEquivalent(primaryKey.first ?? "r")
          ).disabled(
            store.active || !store.ready || store.page != .scan)
          Button(store.paused ? "Resume" : "Pause") { store.pause() }.keyboardShortcut("p")
            .disabled(!store.isScan)
          Button("Next File to Review") { store.nextUndecided(after: store.focus) }
            .keyboardShortcut("]", modifiers: .command).disabled(
              store.page != .review || store.historical || store.unresolved.isEmpty)
          Button("Preview Renames…") { store.reviewChanges() }.keyboardShortcut(
            .return, modifiers: .command
          ).disabled(
            store.page != .review || store.historical || store.assigned.isEmpty || store.active
              || store.confirm || !store.conflicts.isEmpty)
          Button("Stop") { store.stop() }.keyboardShortcut(".").disabled(!store.canCancel)
        }
      }
    Settings { Preferences().environmentObject(store) }
    MenuBarExtra(isInserted: $menu) {
      MenuStatus().environmentObject(store)
    } label: {
      Image(systemName: store.isScan ? "waveform" : "film.stack")
    }
  }
  @MainActor func capture(_ name: String) async throws {
    try await Task.sleep(for: .milliseconds(250))
    #if UI_CAPTURE
      guard let folder = ProcessInfo.processInfo.environment["EM_TEST_SCREENSHOTS"],
        let window = NSApp.windows.first(where: { $0.isVisible && $0.frame.width > 900 })
      else { return }
      for (width, height) in [(1230, 760), (970, 630)] {
        window.setContentSize(.init(width: width, height: height))
        window.center()
        window.makeKeyAndOrderFront(nil)
        try await Task.sleep(for: .milliseconds(800))
        let target = URL(fileURLWithPath: folder).appendingPathComponent(
          name + String(width) + ".png")
        let content = try await SCShareableContent.currentProcess
        guard let own = content.windows.first(where: { $0.windowID == window.windowNumber }) else {
          throw RunError("Window unavailable")
        }
        let cfg = SCStreamConfiguration()
        cfg.width = Int(own.frame.width)
        cfg.height = Int(own.frame.height)
        cfg.showsCursor = false
        cfg.ignoreShadowsSingleWindow = true
        let cg = try await SCScreenshotManager.captureImage(
          contentFilter: SCContentFilter(desktopIndependentWindow: own), configuration: cfg)
        try NSBitmapImageRep(cgImage: cg).representation(using: .png, properties: [:])?.write(
          to: target)
      }
    #endif
  }
  @MainActor func smoke(_ s: Store) async {
    do {
      guard s.updateReady else { throw RunError("Sparkle unavailable") }
      _ = try await s.call("history")
      let episodes: [JSON] = (1...4).map {
        [
          "episode": $0,
          "title": ["Northbound", "A Quiet Harbor", "The Signal", "Homecoming"][$0 - 1],
          "overview":
            "The crew follows a faint radio signal to a fishing village on the north coast.",
        ]
      }
      let fixture = FileManager.default.temporaryDirectory.appendingPathComponent(
        UUID().uuidString + ".mkv")
      defer { try? FileManager.default.removeItem(at: fixture) }
      let generator = Process()
      generator.executableURL = mediaTools.appendingPathComponent("ffmpeg")
      generator.arguments = [
        "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=size=320x180:rate=5:duration=12",
        "-f", "lavfi", "-i", "anullsrc=duration=12", "-c:v", "ffv1", "-c:a", "aac", fixture.path,
      ]
      try generator.run()
      generator.waitUntilExit()
      guard generator.terminationStatus == 0 else { throw RunError("Video fixture failed") }
      let rows: [JSON] = (1...3).map { i in
        let candidate: JSON = [
          "episode": i, "title": episodes[i - 1].text("title"), "score": i == 2 ? 0.49 : 0.94,
          "method": "subtitle", "unique_hits": 114,
        ]
        return [
          "id": i, "source": i == 2 ? fixture.path : "/Example/Disc 1/title_0" + String(i) + ".mkv",
          "duration_seconds": 12, "status": i == 2 ? "review" : "high", "candidates": [candidate],
          "reason": i == 2
            ? "Two episodes have similar dialogue. Check the preview."
            : "Distinctive dialogue match and clear lead",
          "evidence": [
            "seconds": 2, "query": "we set out before sunrise",
            "reference": "we set out before sunrise",
          ],
        ]
      }
      let plan: JSON = [
        "metadata": ["show": "Coastal Stories", "season": 1, "episodes": episodes], "rows": rows,
        "reference_count": 4,
      ]
      let temp = FileManager.default.temporaryDirectory.appendingPathComponent(
        UUID().uuidString, isDirectory: true)
      try FileManager.default.createDirectory(at: temp, withIntermediateDirectories: false)
      defer { try? FileManager.default.removeItem(at: temp) }
      for name in ["Title_01.mkv", "Title_02.mkv", "Title_03.mkv", "notes.txt"] {
        try Data([1]).write(to: temp.appendingPathComponent(name))
      }
      s.resetScan()
      try await capture("Setup")
      guard s.accept([temp.appendingPathComponent("Title_02.mkv")]) else {
        throw RunError("File selection failed")
      }
      await s.indexTask?.value
      guard s.inventory.map({ $0.name }) == ["Title_02.mkv"] else {
        throw RunError("Incorrect file selection " + s.folderError)
      }
      let observed = try await s.call("watch", s.job.request)
      guard Set(observed.obj("files").keys) == s.included else {
        throw RunError("Worker selection differs")
      }
      guard s.accept([temp]) else { throw RunError("Folder selection failed") }
      await s.indexTask?.value
      guard s.inventory.count == 3, s.included.count == 3, !s.ready else {
        throw RunError("Invalid inventory")
      }
      s.choose(["name": "Coastal Stories", "id": 123])
      s.included.remove(s.inventory[1].id)
      guard s.ready, !s.allFolder else { throw RunError("Invalid selection") }
      try await capture("Files")
      s.display(["path": "fixture-a", "plan": plan])
      s.fresh.insert("fixture-a")
      guard s.assigned.count == 2, s.missing == [2, 4], s.focus == 2 else {
        throw RunError("Invalid review defaults")
      }
      s.select(rows[1], number: 2, confirmed: false)
      guard s.assigned["2"] == nil else { throw RunError("Unverified assignment accepted") }
      try await capture("Matches")
      s.select(rows[1], number: 1, confirmed: true)
      guard s.conflicts == [1] else { throw RunError("Duplicate assignment missed") }
      s.select(rows[1], number: 2, confirmed: true)
      s.omit(1)
      s.display(["path": "fixture-b", "plan": plan], history: true)
      guard s.assigned.isEmpty else { throw RunError("Historical selection") }
      s.display(["path": "fixture-a", "plan": plan])
      guard s.verified["2"] == 2, s.skipped.contains(1), s.assigned["1"] == nil else {
        throw RunError("Lost draft")
      }
      try testPersistence(s, folder: temp)
      try await testSidebar(s)
      try await testQueue(temp)
      try FileManager.default.removeItem(at: temp)
      print("Native interface and worker passed")
      exit(0)
    } catch {
      print(error)
      exit(1)
    }
  }
}

struct Poster: View {
  var path: String
  var width: CGFloat = 66
  var height: CGFloat = 96
  var body: some View {
    let valid = path.range(of: "^/[A-Za-z0-9_.-]+$", options: .regularExpression) != nil
    AsyncImage(url: valid ? URL(string: "https://image.tmdb.org/t/p/w500" + path) : nil) { image in
      image.resizable().scaledToFill()
    } placeholder: {
      ZStack {
        LinearGradient(
          colors: [Color.indigo.opacity(0.85), Color.teal], startPoint: .topLeading,
          endPoint: .bottomTrailing)
        Image(systemName: "film.stack").font(.title).foregroundStyle(.white)
      }
    }.frame(width: width, height: height).clipShape(RoundedRectangle(cornerRadius: 9))
  }
}
@MainActor func folder(_ binding: Binding<String>) {
  let panel = NSOpenPanel()
  panel.canChooseFiles = false
  panel.canChooseDirectories = true
  if panel.runModal() == .OK, let url = panel.url {
    binding.wrappedValue = physicalDirectory(url).path
  }
}
struct FolderField: View {
  let label: String
  @Binding var value: String
  var body: some View {
    LabeledContent(label) {
      Text(value.isEmpty ? "Optional" : value).lineLimit(1).truncationMode(.middle).foregroundStyle(
        .secondary)
      if !value.isEmpty {
        Button("", systemImage: "xmark.circle.fill") { value = "" }.labelsHidden().buttonStyle(
          .plain)
      }
      Button("Choose…") { folder($value) }
    }
  }
}

struct ModelPicker: View {
  @EnvironmentObject var s: Store
  var body: some View {
    Picker("Whisper model", selection: $s.job.model) {
      ForEach(["tiny", "base", "small", "medium", "large-v3", "turbo"], id: \.self) {
        Text($0).tag($0)
      }
    }
  }
}
