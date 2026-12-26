import SwiftUI
import UserNotifications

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
    }.defaultSize(width: 1240, height: 820)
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
          Button("New Scan") { store.page = .scan }.keyboardShortcut("n")
          Button("Scan History") {
            store.page = .history
            store.refreshHistory()
          }.keyboardShortcut("y")
        }
        CommandMenu("Scan") {
          Button("Scan Season") { store.add("scan") }.keyboardShortcut("r").disabled(store.active)
          Button(store.paused ? "Resume" : "Pause") { store.pause() }.keyboardShortcut("p")
            .disabled(!store.isScan)
          Button("Stop") { store.stop() }.keyboardShortcut(".").disabled(!store.canCancel)
        }
      }
    Settings { Preferences().environmentObject(store) }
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
      let rows: [JSON] = (1...3).map { i in
        let candidate: JSON = [
          "episode": i, "title": episodes[i - 1].text("title"), "score": i == 2 ? 0.49 : 0.94,
          "method": "subtitle", "unique_hits": 114,
        ]
        return [
          "id": i, "source": "/Example/Disc 1/title_0" + String(i) + ".mkv",
          "duration_seconds": 1320, "status": i == 2 ? "review" : "high", "candidates": [candidate],
          "reason": "Distinctive dialogue match and clear lead",
          "evidence": [
            "seconds": 124, "query": "we set out before sunrise",
            "reference": "we set out before sunrise",
          ],
        ]
      }
      let plan: JSON = [
        "metadata": ["show": "Coastal Stories", "season": 1, "episodes": episodes], "rows": rows,
        "reference_count": 4,
      ]
      s.display(["plan": plan])
      guard s.assigned.count == 2, s.missing == [2, 4] else {
        throw RunError("Invalid review defaults")
      }
      for page in Page.allCases {
        s.page = page
        try await Task.sleep(for: .milliseconds(350))
        if let folder = ProcessInfo.processInfo.environment["EM_TEST_SCREENSHOTS"],
          [.scan, .review].contains(page),
          let view = NSApp.windows.first(where: {
            $0.isVisible && $0.contentView != nil && $0.frame.width > 900
          })?.contentView,
          let bitmap = view.bitmapImageRepForCachingDisplay(in: view.bounds)
        {
          view.cacheDisplay(in: view.bounds, to: bitmap)
          try bitmap.representation(using: .png, properties: [:])?.write(
            to: URL(fileURLWithPath: folder).appendingPathComponent(page.rawValue + ".png"))
        }
      }
      print("Native interface and worker passed")
      exit(0)
    } catch {
      print(error)
      exit(1)
    }
  }
}

struct Workspace: View {
  @EnvironmentObject var s: Store
  @Environment(\.openSettings) var settings
  var body: some View {
    NavigationSplitView {
      List(selection: $s.page) {
        Section("Library") {
          ForEach([Page.scan, .review, .queue, .history], id: \.self) { page in
            Label(page.rawValue, systemImage: page.icon).tag(page)
              .badge(page == .queue ? s.jobs.count : page == .review ? s.rows.count : 0)
          }
        }
        Section("Automation") {
          Label("Watch Folders", systemImage: Page.watch.icon).tag(Page.watch).badge(
            s.watches.count)
          Label("Activity", systemImage: Page.log.icon).tag(Page.log)
        }
      }.navigationSplitViewColumnWidth(min: 180, ideal: 200, max: 240)
        .safeAreaInset(edge: .bottom) {
          VStack(alignment: .leading, spacing: 8) {
            Label("OpenSubtitles", systemImage: "captions.bubble").font(.headline)
            Text(s.quota).font(.caption).foregroundStyle(.secondary)
            Divider()
            Button("Settings…", systemImage: "gearshape") { settings() }.buttonStyle(.plain)
          }.frame(maxWidth: .infinity, alignment: .leading).padding()
        }
    } detail: {
      VStack(spacing: 0) {
        Group {
          switch s.page {
          case .scan: ScanView()
          case .review: ReviewView()
          case .queue: QueueView()
          case .watch: Watches()
          case .history: HistoryView()
          case .log:
            ScrollView {
              Text(s.logs.joined(separator: "\n")).font(.system(.body, design: .monospaced))
                .textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading).padding()
            }
          }
        }.frame(maxWidth: .infinity, maxHeight: .infinity)
        Divider()
        HStack {
          if s.active {
            if s.isScan {
              ProgressView(value: s.progress).frame(width: 108)
            } else {
              ProgressView().controlSize(.small)
            }
          } else {
            Image(systemName: "checkmark.circle").foregroundStyle(.secondary)
          }
          Text(s.status).font(.callout).lineLimit(2).truncationMode(.middle)
          Spacer()
          if s.isScan { Button(s.paused ? "Resume" : "Pause") { s.pause() } }
          if s.canCancel { Button("Stop", role: .destructive) { s.stop() } }
        }.padding(.horizontal, 16).frame(minHeight: 42).background(.bar)
      }.navigationTitle(s.page.rawValue)
        .toolbar {
          Button("New Scan", systemImage: "plus") { s.page = .scan }
          Button("Settings", systemImage: "gearshape") { settings() }
        }
    }.frame(minWidth: 1010, minHeight: 650)
      .onChange(of: s.page) { _, page in if page == .history && !s.active { s.refreshHistory() } }
      .sheet(isPresented: $s.confirm) { Confirmation() }
      .alert(
        "Episode Matcher",
        isPresented: Binding(
          get: { s.error != nil || !s.info.isEmpty },
          set: {
            if !$0 {
              s.error = nil
              s.info = ""
            }
          })
      ) {
        Button("OK") {
          s.error = nil
          s.info = ""
        }
      } message: {
        Text(s.error ?? s.info)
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
    binding.wrappedValue = url.resolvingSymlinksInPath().path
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

struct ScanView: View {
  @EnvironmentObject var s: Store
  @State var targeted = false
  @State var advanced = false
  var body: some View {
    Form {
      Section("Series") {
        HStack(spacing: 14) {
          Poster(path: s.job.poster, width: 57, height: 82)
          VStack(alignment: .leading, spacing: 8) {
            if s.job.showID > 0 {
              Text(s.job.title).font(.title2.bold())
              Button("Change series") {
                s.job.showID = 0
                s.job.poster = ""
                s.job.title = ""
              }
            } else {
              HStack {
                TextField("Series title, year or tmdb:ID", text: $s.query).textFieldStyle(
                  .roundedBorder
                )
                .onSubmit { if !s.query.isEmpty && !s.active { s.lookup() } }
                Button("Find Series") { s.lookup() }.disabled(s.query.isEmpty || s.active)
              }
              Text("For example, Parks and Recreation (2009)").foregroundStyle(.secondary)
            }
          }
          Spacer()
          Text("Season")
          TextField("", value: $s.job.season, format: .number).frame(width: 42).textFieldStyle(
            .roundedBorder)
          Stepper("", value: $s.job.season, in: 0...999).labelsHidden()
        }.padding(.vertical, 4)
        ForEach(s.shows.indices, id: \.self) { i in
          let show = s.shows[i]
          Button {
            s.choose(show)
          } label: {
            HStack {
              Poster(path: show.text("poster_path"), width: 38, height: 55)
              VStack(alignment: .leading) {
                Text(show.text("name") + "  " + show.text("first_air_date").prefix(4)).font(
                  .headline)
                Text(show.text("overview")).foregroundStyle(.secondary).lineLimit(2)
              }
              Spacer()
              Image(systemName: "chevron.right")
            }.contentShape(Rectangle())
          }.buttonStyle(.plain)
        }
      }
      Section("Media") {
        Button {
          folder($s.job.folder)
          s.job.files = []
        } label: {
          VStack(spacing: 7) {
            Image(systemName: "folder.badge.plus").font(.system(size: 30)).foregroundStyle(
              Color.accentColor)
            Text(s.job.folder.isEmpty ? "Drop a folder or MKV files here" : s.job.folder).font(
              .headline
            ).lineLimit(1).truncationMode(.middle)
            Text(
              s.job.files.isEmpty
                ? "Click to choose a folder"
                : "\(s.job.files.count) selected files • click to change"
            ).foregroundStyle(.secondary)
          }.padding(16).frame(maxWidth: .infinity)
            .background(
              Color.accentColor.opacity(targeted ? 0.15 : 0.04),
              in: RoundedRectangle(cornerRadius: 12)
            )
            .overlay(
              RoundedRectangle(cornerRadius: 12).strokeBorder(
                .tint.opacity(0.6), style: StrokeStyle(lineWidth: 1, dash: [6, 4])))
        }.buttonStyle(.plain)
          .dropDestination(for: URL.self) { urls, _ in
            accept(urls)
          } isTargeted: {
            targeted = $0
          }
        Toggle("Include subfolders", isOn: $s.job.recursive)
        FolderField(label: "Plex or Jellyfin TV root", value: $s.job.output)
        HStack {
          Text(
            s.job.output.isEmpty ? "Rename in place after review" : "Organize by show and season"
          ).foregroundStyle(.secondary)
          Spacer()
          Button("Test Folders") {
            s.perform("volume", s.job.request) { s.info = $0.text("message") }
          }.disabled(s.active || s.job.folder.isEmpty)
        }
      }
      Section {
        DisclosureGroup("Matching options", isExpanded: $advanced) {
          FolderField(label: "Local subtitles", value: $s.job.refs)
          Picker("References per episode", selection: $s.job.variants) {
            Text("Local only").tag(0)
            ForEach(1...3, id: \.self) { Text("Up to \($0)").tag($0) }
          }
          Toggle("Import missing references from Desktop/episode-matcher", isOn: $s.job.importOld)
          Picker("Speech recognition", selection: $s.job.audio) {
            Text("When needed").tag("auto")
            Text("Always").tag("always")
            Text("Off").tag("off")
          }
          Picker("Device", selection: $s.job.device) {
            Text("Auto • Metal, then CPU").tag("auto")
            Text("Metal").tag("mps")
            Text("CPU").tag("cpu")
          }
          ModelPicker()
          Text(
            "Extra references may use more OpenSubtitles downloads. Speech recognition runs locally."
          ).font(.caption).foregroundStyle(.secondary)
        }
      }
    }.formStyle(.grouped)
      .safeAreaInset(edge: .bottom) {
        HStack {
          Button("Watch Folder", systemImage: "eye") { s.add("watch") }.disabled(
            !s.job.files.isEmpty)
          Spacer()
          Button("Add to Queue") { s.add("queue") }
          Button(s.jobs.isEmpty ? "Scan Season" : "Add & Run Queue", systemImage: "play.fill") {
            s.add("scan")
          }.buttonStyle(.borderedProminent).disabled(s.active)
        }.controlSize(.large).padding().background(.bar)
          .disabled(s.job.showID == 0 || s.job.folder.isEmpty)
      }
  }
  func accept(_ urls: [URL]) -> Bool {
    guard let first = urls.first, urls.allSatisfy({ $0.isFileURL }) else { return false }
    if urls.count == 1, (try? first.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true
    {
      s.job.folder = first.path
      s.job.files = []
      return true
    }
    let dir = first.deletingLastPathComponent().path
    guard
      urls.allSatisfy({
        $0.pathExtension.lowercased() == "mkv" && $0.deletingLastPathComponent().path == dir
      })
    else {
      s.error = "Drop a single folder or MKV files from the same folder."
      return false
    }
    s.job.folder = dir
    s.job.files = urls.map(\.path)
    return true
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
