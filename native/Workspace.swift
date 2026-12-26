import SwiftUI

struct Workspace: View {
  @EnvironmentObject var s: Store
  @Environment(\.openSettings) var settings

  var body: some View {
    NavigationSplitView {
      List(selection: $s.page) {
        Section("Workspace") {
          item(.scan)
          item(.review, s.rows.count)
          item(.queue, s.jobs.count)
        }
        Section("Library") {
          item(.history)
          item(.watch, s.watches.count)
          item(.log)
        }
      }.listStyle(.sidebar)
        .navigationSplitViewColumnWidth(min: 172, ideal: 199, max: 226)
        .safeAreaInset(edge: .bottom) {
          VStack(alignment: .leading, spacing: 12) {
            if s.isScan, let first = s.jobs.first {
              Button {
                s.page = .queue
              } label: {
                VStack(alignment: .leading, spacing: 6) {
                  Label(
                    s.paused ? "Paused" : "Scanning",
                    systemImage: s.paused ? "pause.circle" : "waveform"
                  ).font(.headline)
                  Text(first.title).lineLimit(1)
                  ProgressView(value: s.progress)
                }.padding(10).background(
                  .quaternary.opacity(0.55), in: RoundedRectangle(cornerRadius: 10))
              }.buttonStyle(.plain)
            }
            Divider()
            Button {
              s.settingsTab = 0
              settings()
            } label: {
              Label("Settings…", systemImage: "gearshape").frame(
                maxWidth: .infinity, alignment: .leading
              ).contentShape(Rectangle())
            }.buttonStyle(.plain).help("Accounts, speech models and updates (⌘,)")
          }.padding(16)
        }
    } detail: {
      VStack(spacing: 0) {
        Group {
          switch s.page {
          case .scan: ScanView()
          case .review: ReviewView().id(s.planPath)
          case .queue: QueueView()
          case .watch: Watches()
          case .history: HistoryView()
          case .log: Activity()
          }
        }.frame(maxWidth: .infinity, maxHeight: .infinity)
        if s.active && s.busy != "watch" && !(s.page == .queue && s.isScan) {
          Divider()
          HStack(spacing: 12) {
            if s.isScan {
              ProgressView(value: s.progress).frame(width: 108)
            } else {
              ProgressView().controlSize(.small)
            }
            Text(s.status).lineLimit(1).truncationMode(.middle)
            Spacer()
            TaskControls()
          }.padding(.horizontal).frame(height: 44).background(.bar)
        }
      }.navigationTitle(s.page.rawValue)
        .navigationSubtitle(subtitle)
        .toolbar {
          ToolbarItemGroup(placement: .primaryAction) {
            if s.page == .scan {
              Button("Open Folder", systemImage: "folder") { s.browse() }.help(
                "Choose video folder (⌘O)")
              Button("Scan Options", systemImage: "slider.horizontal.3") { s.optionsOpen = true }
                .help("Subtitles, speech and destination")
            }
            if s.page == .history {
              Button("Refresh", systemImage: "arrow.clockwise") { s.refreshHistory() }.disabled(
                s.active)
            }
            Button("New Scan", systemImage: "plus") { s.startNewScan() }.help(
              "Start a new scan (⌘N)")
          }
        }
    }.frame(minWidth: 960, minHeight: 610)
      .onChange(of: s.page) { _, page in if page == .history && !s.active { s.refreshHistory() } }
      .onChange(of: s.busy) { old, new in
        if new.isEmpty && s.page == .history
          && ["scan", "watch", "search", "download"].contains(old)
        {
          s.refreshHistory()
        }
      }
      .sheet(isPresented: $s.confirm) { Confirmation() }
      .sheet(isPresented: $s.optionsOpen) { ScanOptions() }
      .alert("Start a new scan?", isPresented: $s.confirmReset) {
        Button("Cancel", role: .cancel) {}
        Button("Clear Setup") { s.resetScan() }
      } message: {
        Text(
          "This clears the current setup. Queued scans and review choices will stay as they are.")
      }
      .alert(
        s.error != nil ? "Couldn’t complete the action" : "Episode Matcher",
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
  func item(_ page: Page, _ count: Int = 0) -> some View {
    Label(page.rawValue, systemImage: page.icon).tag(page).badge(count)
  }
  var subtitle: String {
    switch s.page {
    case .scan:
      return s.job.folder.isEmpty
        ? "One season at a time" : "\(s.included.count) of \(s.inventory.count) videos selected"
    case .review:
      return s.rows.isEmpty ? "" : s.meta.text("show") + " • Season \(s.meta.int("season"))"
    case .queue: return "\(s.jobs.count) queued • \(s.completed.count) completed"
    case .history: return "Saved on this Mac"
    case .watch: return "Monitored while the app is open"
    case .log: return "This session"
    }
  }
}
struct TaskControls: View {
  @EnvironmentObject var s: Store
  var body: some View {
    if s.isScan {
      Button(s.paused ? "Resume" : "Pause", systemImage: s.paused ? "play.fill" : "pause.fill") {
        s.pause()
      }
    }
    if s.canCancel { Button(s.isScan ? "Stop" : "Cancel", role: .destructive) { s.stop() } }
  }
}
struct EmptyPane: View {
  var icon: String, title: String, detail: String, action: String
  var perform: () -> Void
  var body: some View {
    VStack(spacing: 12) {
      Image(systemName: icon).font(.system(size: 44, weight: .light)).foregroundStyle(.tint)
      Text(title).font(.title2.bold())
      Text(detail).foregroundStyle(.secondary).multilineTextAlignment(.center).lineSpacing(3)
        .fixedSize(horizontal: false, vertical: true)
      Button(action, action: perform).controlSize(.large).buttonStyle(.borderedProminent).padding(
        .top, 6)
    }.frame(maxWidth: 360).padding(24).frame(maxWidth: .infinity, maxHeight: .infinity)
  }
}
struct PanelHeader: View {
  var title: String
  var hint: String
  var body: some View {
    VStack(alignment: .leading, spacing: 5) {
      Text(title).font(.system(size: 19, weight: .semibold))
      Text(hint).font(.callout).foregroundStyle(.secondary).fixedSize(
        horizontal: false, vertical: true)
    }.frame(maxWidth: .infinity, alignment: .leading)
  }
}
struct FinderLink: View {
  let path: String
  var body: some View {
    Button {
      NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
    } label: {
      Label(fileName(path), systemImage: "folder.fill").lineLimit(1).truncationMode(.middle)
    }.buttonStyle(.link).help("Show in Finder • " + path)
  }
}
struct Activity: View {
  @EnvironmentObject var s: Store
  @State private var query = ""
  var body: some View {
    let entries = s.logs.filter { query.isEmpty || $0.localizedCaseInsensitiveContains(query) }
    VStack(spacing: 0) {
      HStack {
        TextField("Filter activity", text: $query).textFieldStyle(.roundedBorder).frame(
          maxWidth: 310)
        Spacer()
        Button("Copy Log") {
          NSPasteboard.general.clearContents()
          NSPasteboard.general.setString(entries.joined(separator: "\n"), forType: .string)
        }.disabled(entries.isEmpty)
        Button("Clear") { s.logs = [] }.disabled(s.logs.isEmpty)
      }.padding()
      Divider()
      if s.logs.isEmpty {
        EmptyPane(
          icon: "waveform", title: "No activity yet",
          detail: "Scan progress, warnings and file changes will appear here.",
          action: "Set Up Scan"
        ) { s.page = .scan }
      } else {
        List(entries.indices.reversed(), id: \.self) { i in
          Text(entries[i]).font(.system(.callout, design: .monospaced)).textSelection(.enabled)
            .padding(.vertical, 4)
        }.overlay { if entries.isEmpty { ContentUnavailableView.search(text: query) } }
      }
    }
  }
}
