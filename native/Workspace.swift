import QuickLook
import SwiftUI

struct Workspace: View {
  @EnvironmentObject var s: Store
  @Environment(\.openSettings) var settings

  @State private var sidebarVisible = true
  var body: some View {
    HStack(spacing: 0) {
      if sidebarVisible {
        VStack(spacing: 0) {
          VStack(alignment: .leading, spacing: 3) {
            heading("Workspace")
            item(.dashboard)
            item(.scan)
            item(.review, s.rows.count)
            item(.queue, s.jobs.count)
            heading("Library").padding(.top, 12)
            item(.history)
            item(.watch, s.watches.count)
            item(.log)
          }.padding(.horizontal, 8).padding(.vertical, 10)
          Spacer(minLength: 8)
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
            }.buttonStyle(.plain).background {
              if CommandLine.arguments.contains("--native-test") {
                SidebarProbe(name: "Settings").allowsHitTesting(false)
              }
            }.help("Accounts, speech models and updates (⌘,)")
          }.padding(16)
        }.frame(width: 199).background(.bar)
        Divider()
      }
      VStack(spacing: 0) {
        Group {
          switch s.page {
          case .dashboard: Dashboard()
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
      }.frame(maxWidth: .infinity, maxHeight: .infinity)
    }.frame(minWidth: 960, minHeight: 610)
      .navigationTitle(s.page.rawValue)
      .navigationSubtitle(subtitle)
      .toolbar {
        ToolbarItem(placement: .navigation) {
          Button("Toggle Sidebar", systemImage: "sidebar.left") { sidebarVisible.toggle() }
            .keyboardShortcut("s", modifiers: [.command, .control])
            .help("Show or hide the sidebar")
        }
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

      .onChange(of: s.page) { _, page in
        if (page == .history || page == .dashboard) && !s.active { s.refreshHistory() }
      }
      .onChange(of: s.busy) { old, new in
        if new.isEmpty && s.page == .history
          && ["scan", "watch", "search", "download"].contains(old)
        {
          s.refreshHistory()
        }
      }
      .quickLookPreview($s.quickLook)
      .sheet(isPresented: $s.welcome) { Welcome() }
      .sheet(isPresented: $s.recoveryOpen) { RecoveryCenter() }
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
  func heading(_ label: String) -> some View {
    Text(label).font(.caption.bold()).foregroundStyle(.secondary)
      .padding(.horizontal, 8).padding(.bottom, 3).accessibilityAddTraits(.isHeader)
  }
  func item(_ page: Page, _ count: Int = 0) -> some View {
    let selected = s.page == page
    return Button {
      s.page = page
    } label: {
      HStack(spacing: 6) {
        Image(systemName: page.icon).frame(width: 20).accessibilityHidden(true)
        Text(page.rawValue).lineLimit(1).minimumScaleFactor(0.88)
        Spacer(minLength: 0)
        if count > 0 { Text(String(count)).font(.caption.monospacedDigit()) }
      }.padding(.horizontal, 8).frame(maxWidth: .infinity, minHeight: 32, alignment: .leading)
        .contentShape(Rectangle())
    }
    .buttonStyle(SidebarStyle(selected: selected))
    .accessibilityAddTraits(selected ? .isSelected : [])
    .background {
      if CommandLine.arguments.contains("--native-test") {
        SidebarProbe(name: page.rawValue).allowsHitTesting(false)
      }
    }
  }
  var subtitle: String {
    switch s.page {
    case .dashboard: return "Scans and storage"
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

private struct SidebarStyle: ButtonStyle {
  let selected: Bool
  @State private var hovered = false
  func makeBody(configuration: Configuration) -> some View {
    configuration.label
      .foregroundStyle(
        selected ? Color(nsColor: .alternateSelectedControlTextColor) : Color.primary
      )
      .background(
        selected
          ? Color(nsColor: .selectedContentBackgroundColor)
          : Color.primary.opacity(hovered ? 0.08 : 0), in: RoundedRectangle(cornerRadius: 8)
      )
      .opacity(configuration.isPressed ? 0.65 : 1)
      .onHover { hovered = $0 }
  }
}
