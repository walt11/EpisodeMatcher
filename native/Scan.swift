import SwiftUI

struct ScanView: View {
  @EnvironmentObject var s: Store
  @State private var over = false
  @State private var confirmWatch = false
  @Environment(\.openSettings) var settings
  var body: some View {
    GeometryReader { proxy in
      HStack(spacing: 0) {
        VStack(spacing: 0) {
          ScanWorkspace()
        }.frame(maxWidth: .infinity, maxHeight: .infinity)
          .background(Color(nsColor: .textBackgroundColor))
          .overlay {
            if over {
              RoundedRectangle(cornerRadius: 14).fill(Color.accentColor.opacity(0.08)).stroke(
                .tint, lineWidth: 3
              ).padding(8).allowsHitTesting(false)
            }
          }
          .dropDestination(for: URL.self) { urls, _ in
            s.accept(urls)
          } isTargeted: {
            over = $0
          }
        Divider()
        VStack(spacing: 0) {
          ScrollView {
            VStack(alignment: .leading, spacing: 19) {
              PanelHeader(
                title: "Match a season",
                hint: "Find the series, then select the season on your disc.")
              if !s.favorites.isEmpty {
                Menu("Saved folders") {
                  ForEach(s.favorites, id: \.self) { path in
                    Button(path) { s.accept([URL(fileURLWithPath: path)]) }
                  }
                }
              }
              SeriesSearch()
              Divider()
              VStack(alignment: .leading, spacing: 10) {
                HStack {
                  Text("Rename location").font(.headline)
                  Spacer()
                  Button("Change…") { folder($s.job.output) }.buttonStyle(.link)
                }
                if s.job.output.isEmpty {
                  Label("Keep files in their current folders", systemImage: "folder")
                    .foregroundStyle(.secondary)
                } else {
                  FinderLink(path: s.job.output)
                  Button("Rename in place instead") { s.job.output = "" }.buttonStyle(.link)
                }
              }
              Divider()
              VStack(alignment: .leading, spacing: 9) {
                HStack {
                  Text("Matching").font(.headline)
                  Spacer()
                  Button("Options…") { s.optionsOpen = true }.buttonStyle(.link)
                }
                Label(
                  s.job.variants == 0
                    ? "Local subtitles only"
                    : "Up to \(s.job.variants) subtitle \(s.job.variants==1 ? "version":"versions") per episode",
                  systemImage: "captions.bubble")
                Label(
                  s.job.audio == "off"
                    ? "Speech recognition off"
                    : s.job.audio == "always" ? "Always check audio" : "Check audio if needed",
                  systemImage: "waveform")
              }.foregroundStyle(.secondary)
              if s.job.showID == 0 {
                Button("Set Up Accounts…", systemImage: "key") {
                  s.settingsTab = 0
                  settings()
                }.buttonStyle(.link)
                  .help("Connect TMDB for series search and OpenSubtitles for dialogue matching")
              }
            }.padding(20).frame(maxWidth: .infinity, alignment: .leading)
          }
          Divider()
          VStack(alignment: .leading, spacing: 11) {
            Label(
              s.ready ? "You’ll review matches before renaming." : s.nextStep,
              systemImage: s.ready ? "checkmark.shield" : "info.circle"
            )
            .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            HStack {
              Button {
                s.add("scan")
              } label: {
                Label(s.jobs.isEmpty ? "Scan Season" : "Add & Run Queue", systemImage: "play.fill")
                  .frame(maxWidth: .infinity)
              }.buttonStyle(.borderedProminent).disabled(!s.ready || s.active).help(
                "Scan without renaming (⌘R)")
              Menu {
                Button("Add to Queue", systemImage: "text.badge.plus") { s.add("queue") }.disabled(
                  !s.ready)
                Button("Watch This Folder…", systemImage: "eye") { confirmWatch = true }.disabled(
                  !s.ready || !s.allFolder)
                Divider()
                Button("Test Folder Access…", systemImage: "externaldrive") {
                  s.perform("volume", s.job.request) { s.info = $0.text("message") }
                }.disabled(s.job.folder.isEmpty || s.active)
              } label: {
                Image(systemName: "ellipsis")
              }.menuIndicator(.hidden).fixedSize().help("Queue, watch or test folders")
                .accessibilityLabel("More scan actions")
            }.controlSize(.large)
            Button("Add to Queue") { s.add("queue") }.disabled(!s.ready || s.running).frame(
              maxWidth: .infinity
            ).buttonStyle(.link)
          }.padding(18).background(.bar)
        }.frame(width: min(380, max(316, proxy.size.width * 0.36))).background(
          Color(nsColor: .windowBackgroundColor))
      }
    }.alert("Watch this folder?", isPresented: $confirmWatch) {
      Button("Cancel", role: .cancel) {}
      Button("Start Watching") { s.add("watch") }
    } message: {
      Text(
        "Scan existing and new videos in \(s.job.folder) for \(s.job.title), season \(s.job.season). Automatic scans can use subtitle downloads. You approve all renames."
      )
    }
  }
}
struct DropZone: View {
  @EnvironmentObject var s: Store
  var body: some View {
    VStack(spacing: 0) {
      VStack(spacing: 13) {
        ZStack {
          Image(systemName: "folder.fill").font(.system(size: 84)).foregroundStyle(
            .linearGradient(colors: [.cyan, .blue], startPoint: .top, endPoint: .bottom)
          ).shadow(color: .blue.opacity(0.14), radius: 8, y: 6)
          Image(systemName: "film").font(.system(size: 30, weight: .medium)).foregroundStyle(.white)
            .offset(y: 6)
        }.padding(.bottom, 6).accessibilityHidden(true)
        Text("Add your videos").font(.system(size: 25, weight: .semibold))
        Text("Drop a folder or MKV files from one season here.").foregroundStyle(.secondary)
          .multilineTextAlignment(.center).frame(maxWidth: 295)
        Button("Choose Folder…") { s.browse() }.controlSize(.large).buttonStyle(.borderedProminent)
          .padding(.top, 8)
        Button("Choose Individual Files…") { s.browse(files: true) }.buttonStyle(.link)
      }.padding(24).frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color.accentColor.opacity(0.035), in: RoundedRectangle(cornerRadius: 18))
        .overlay(
          RoundedRectangle(cornerRadius: 18).strokeBorder(
            Color.accentColor.opacity(0.38), style: StrokeStyle(lineWidth: 1.5, dash: [7, 5])))
      HStack(spacing: 10) {
        Label("Choose videos", systemImage: "1.circle.fill").foregroundStyle(.tint)
        Image(systemName: "chevron.right")
        Text("Scan")
        Image(systemName: "chevron.right")
        Text("Review & rename")
      }.font(.callout).foregroundStyle(.secondary).padding(.top, 20)
    }.padding(24)
  }
}
struct FileBrowser: View {
  @EnvironmentObject var s: Store
  var body: some View {
    VStack(spacing: 0) {
      HStack {
        VStack(alignment: .leading, spacing: 4) {
          FinderLink(path: s.job.folder)
          Text(s.job.folder).lineLimit(1).truncationMode(.middle).font(.caption).foregroundStyle(
            .secondary
          ).help(s.job.folder)
        }
        Spacer()
        Menu("Change…") {
          Button("Choose Folder…") { s.browse() }
          Button("Choose Videos…") { s.browse(files: true) }
          Divider()
          if s.favorites.contains(s.job.folder) {
            Button("Remove from Saved Folders") { s.favorites.removeAll { $0 == s.job.folder } }
          } else {
            Button("Save Folder") { s.favorites.append(s.job.folder) }
          }
          Button("Clear Selection") { s.clearSource() }
        }.fixedSize()
      }.padding()
      Divider()
      HStack {
        Toggle("Include subfolders", isOn: $s.job.recursive).disabled(!s.job.files.isEmpty)
          .onChange(of: s.job.recursive) { _, _ in
            if !s.job.folder.isEmpty { s.index(keepExclusions: true) }
          }
        Spacer()
        Button("Refresh", systemImage: "arrow.clockwise") { s.index(keepExclusions: true) }
          .labelStyle(.iconOnly).help("Refresh file list")
      }.padding(.horizontal).padding(.vertical, 10)
      if s.indexing {
        ProgressView("Reading videos…").frame(maxWidth: .infinity, maxHeight: .infinity)
      } else if !s.folderError.isEmpty {
        EmptyPane(
          icon: "folder.badge.questionmark", title: "No videos available", detail: s.folderError,
          action: "Choose Folder…"
        ) { s.browse() }
      } else {
        Table(s.inventory, selection: $s.fileSelection) {
          TableColumn("Use") { file in
            Toggle(
              "Include " + file.name,
              isOn: Binding(
                get: { s.included.contains(file.id) },
                set: { on in
                  if on { s.included.insert(file.id) } else { s.included.remove(file.id) }
                })
            ).labelsHidden().toggleStyle(.checkbox)
          }.width(35)
          TableColumn("Video") { file in
            HStack {
              Image(systemName: "film").foregroundStyle(.secondary)
              VStack(alignment: .leading, spacing: 2) {
                Text(file.name).lineLimit(1).truncationMode(.middle)
                let parent = URL(fileURLWithPath: file.id).deletingLastPathComponent().path
                if parent.hasPrefix(s.job.folder + "/") {
                  Text(String(parent.dropFirst(s.job.folder.count + 1))).font(.caption)
                    .foregroundStyle(.secondary).lineLimit(1)
                }
              }
            }.padding(.vertical, 5).help(file.id)
          }
          TableColumn("Size") { file in
            Text(file.size).foregroundStyle(.secondary).monospacedDigit()
          }.width(80)
        }.contextMenu(forSelectionType: String.self) { paths in
          Button("Include Selected") { s.included.formUnion(paths) }
          Button("Exclude Selected") { s.included.subtract(paths) }
          Button("Quick Look") {
            if let first = paths.first { s.quickLook = URL(fileURLWithPath: first) }
          }
          Button("Show in Finder") {
            NSWorkspace.shared.activateFileViewerSelecting(paths.map { URL(fileURLWithPath: $0) })
          }
        } primaryAction: { paths in
          if let first = paths.first { NSWorkspace.shared.open(URL(fileURLWithPath: first)) }
        }.onKeyPress(.space) {
          if let path = s.fileSelection.first { s.quickLook = URL(fileURLWithPath: path) }
          return .handled
        }
      }
      Divider()
      HStack {
        Button("Select All") { s.included = Set(s.inventory.map(\.id)) }
        Button("Deselect All") { s.included = [] }
        Spacer()
        Text("\(s.included.count) selected").foregroundStyle(.secondary)
      }.padding().disabled(s.inventory.isEmpty)
    }
  }
}
struct SeriesSearch: View {
  @EnvironmentObject var s: Store
  var body: some View {
    VStack(alignment: .leading, spacing: 12) {
      if s.job.showID > 0 {
        HStack {
          Poster(path: s.job.poster, width: 49, height: 70)
          VStack(alignment: .leading, spacing: 5) {
            Text(s.job.title).font(.headline).lineLimit(3)
            Button("Change Series") {
              s.job.showID = 0
              s.job.title = ""
              s.job.poster = ""
              s.searchIssue = ""
            }.buttonStyle(.link)
          }
          Spacer()
        }
      } else {
        VStack(alignment: .leading, spacing: 7) {
          Picker(
            "Series source",
            selection: Binding(
              get: { s.job.maze == true },
              set: {
                s.job.maze = $0
                if $0 { s.job.importOld = false }
                s.shows = []
                s.searchIssue = ""
              })
          ) {
            Text("TMDB").tag(false)
            Text("TVmaze").tag(true)
          }.pickerStyle(.segmented).labelsHidden().disabled(s.active)
          if s.job.maze == true { Text("OpenSubtitles uses the linked IMDb series. Local files also work.").font(.caption) }
          HStack(spacing: 6) {
            TextField("Title or title (year)", text: $s.query).textFieldStyle(.roundedBorder)
              .onSubmit { s.lookup() }
              .onChange(of: s.query) { _, _ in
                s.shows = []
                s.searchIssue = ""
              }
            Button("Find") { s.lookup() }.disabled(
              s.active || s.query.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
          }.controlSize(.large)
          if s.busy == "search" {
            Text("Searching…").foregroundStyle(.secondary)
          } else if !s.searchIssue.isEmpty {
            Text(
              s.searchIssue.contains("TMDB_TOKEN")
                ? "Connect TMDB in Settings to look up shows." : s.searchIssue
            ).foregroundStyle(.orange).fixedSize(horizontal: false, vertical: true)
          }
        }
        if !s.shows.isEmpty {
          Text("Choose a series").font(.headline)
          ForEach(Array(s.shows.enumerated()), id: \.offset) { _, show in
            Button {
              s.choose(show)
            } label: {
              HStack {
                Poster(path: show.text("poster_path"), width: 38, height: 54)
                VStack(alignment: .leading) {
                  Text(show.text("name")).bold()
                  Text(String(show.text("first_air_date").prefix(4))).foregroundStyle(.secondary)
                  Text(show.text("overview")).font(.caption).lineLimit(2)
                }
                Spacer()
                Image(systemName: "chevron.right").foregroundStyle(.secondary)
              }.contentShape(Rectangle())
            }.buttonStyle(.plain)
          }
        }
      }
      if s.job.maze == true {
        Link("Data from TVmaze · CC BY-SA", destination: URL(string: "https://www.tvmaze.com/api")!)
      }
      HStack {
        Text("Season").font(.headline)
        Spacer()
        if s.job.season == 0 { Text("Specials").foregroundStyle(.secondary) }
        TextField("Season", value: $s.job.season, format: .number).frame(width: 54).textFieldStyle(
          .roundedBorder
        ).multilineTextAlignment(.center)
        Stepper("Season", value: $s.job.season, in: 0...999).labelsHidden()
      }
    }
  }
}
struct ScanOptions: View {
  @EnvironmentObject var s: Store
  @Environment(\.dismiss) var dismiss
  var body: some View {
    VStack(spacing: 0) {
      PanelHeader(
        title: "Scan options", hint: "These settings apply to the season you’re setting up."
      ).padding(20)
      Form {
        Section("Reference subtitles") {
          FolderField(label: "Local SRT, VTT or TXT files", value: $s.job.refs)
          Picker("Reference versions per episode", selection: $s.job.variants) {
            Text("Local only").tag(0)
            ForEach(1...3, id: \.self) { Text("Up to \($0)").tag($0) }
          }
          Text(
            "Include the episode code in each filename, for example S01E02.srt. Online versions may use OpenSubtitles downloads."
          ).font(.callout).foregroundStyle(.secondary)
          if s.job.maze != true {
            Toggle("Import missing references from Desktop/episode-matcher", isOn: $s.job.importOld)
          }
          if !s.job.selections.isEmpty {
            Text(s.job.variants == 0 ? "Manual online choices are paused in Local only." : "Selected listings take priority over other references.")
          }
        }
        Section("Local speech recognition") {
          Picker("Check audio", selection: $s.job.audio) {
            Text("When needed").tag("auto")
            Text("Always").tag("always")
            Text("Never").tag("off")
          }
          ModelPicker().disabled(s.job.audio == "off")
          Picker("Processor", selection: $s.job.device) {
            Text("Automatic").tag("auto")
            Text("Apple Metal").tag("mps")
            Text("CPU").tag("cpu")
          }.disabled(s.job.audio == "off")
        }
        Section("After review") {
          FolderField(label: "Plex or Jellyfin TV root", value: $s.job.output)
          Text(
            "Leave blank to rename in place. For other volumes, enable Verified Transfer in Naming."
          )
          .foregroundStyle(.secondary)
        }
      }.formStyle(.grouped)
      HStack {
        Spacer()
        Button("Done") { dismiss() }.keyboardShortcut(.defaultAction)
      }.padding()
    }.frame(width: 570, height: 570)
  }
}
