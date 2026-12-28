import SwiftUI
import UserNotifications

struct QueueView: View {
  @EnvironmentObject var s: Store
  var body: some View {
    if s.jobs.isEmpty && s.completed.isEmpty {
      EmptyPane(
        icon: "square.stack.3d.up", title: "No seasons in the queue",
        detail:
          "Choose your videos and select Add to Queue for each season. Run them together when you’re ready.",
        action: "Set Up Scan"
      ) { s.page = .scan }
    } else {
      VStack(spacing: 0) {
        if s.isScan, let task = s.jobs.first {
          VStack(alignment: .leading, spacing: 9) {
            HStack {
              Text(s.paused ? "Paused" : "Scanning \(task.title) · Season \(task.season)").font(
                .title3.bold())
              Spacer()
              TaskControls()
            }
            ProgressView(value: s.progress)
            Text(s.status).foregroundStyle(.secondary).lineLimit(2).truncationMode(.middle)
          }.padding(20).background(.bar)
        }
        List {
          if !s.jobs.isEmpty {
            Section("Up next") {
              ForEach(s.jobs) { job in
                HStack(spacing: 12) {
                  JobTitle(job: job)
                  if let problem = job.failure {
                    VStack {
                      Text(problem).foregroundStyle(.orange).lineLimit(3)
                      Text(job.retryAfter == nil ? "Run Queue to retry" : "Waiting to retry").font(
                        .caption)
                    }
                  }
                  Spacer()
                  if job.id == s.jobs.first?.id && s.running {
                    Label(
                      s.paused ? "Paused" : "In progress",
                      systemImage: s.paused ? "pause.circle" : "waveform"
                    ).foregroundStyle(.tint)
                  } else {
                    Button("Edit…") {
                      s.setup(job)
                      s.jobs.removeAll { $0.id == job.id }
                    }.help("Return this season to setup and remove it from the queue").disabled(
                      s.running)
                    Button("Remove", systemImage: "xmark.circle") {
                      s.jobs.removeAll { $0.id == job.id }
                    }.labelStyle(.iconOnly).help("Remove from queue")
                  }
                }.padding(.vertical, 6)
              }.onMove { source, to in
                if !s.running { s.jobs.move(fromOffsets: source, toOffset: to) }
              }
            }
          }
          if !s.completed.isEmpty {
            Section("Completed this session") {
              ForEach(s.completed) { item in
                HStack(spacing: 12) {
                  JobTitle(job: item.job)
                  Spacer()
                  Text("\(item.count) videos").foregroundStyle(.secondary)
                  Button("Reload Matches") {
                    s.openPlan(item.path)
                  }.disabled(s.active)
                }.padding(.vertical, 6)
              }
            }
          }
        }
        Divider()
        HStack {
          Button("Add Season…", systemImage: "plus") { s.resetScan() }
          Spacer()
          Text("Scan only. You approve renames.").foregroundStyle(.secondary)
          if !s.jobs.isEmpty && !s.running {
            Button("Run Queue", systemImage: "play.fill") { s.runQueue() }.disabled(s.active)
              .buttonStyle(.borderedProminent)
          }
        }.padding().background(.bar)
      }
    }
  }
}
struct JobTitle: View {
  var job: Job
  var body: some View {
    Poster(path: job.poster, width: 40, height: 56)
    VStack(alignment: .leading, spacing: 5) {
      Text(job.title + " · Season \(job.season)").font(.headline).lineLimit(1)
      FinderLink(path: job.folder)
      Text(
        job.files.isEmpty
          ? job.recursive ? "Entire folder and subfolders" : "Top-level files"
          : "\(job.files.count) videos selected"
      ).foregroundStyle(.secondary).font(.caption)
    }
  }
}
struct Watches: View {
  @EnvironmentObject var s: Store
  var body: some View {
    if s.watches.isEmpty {
      EmptyPane(
        icon: "folder.badge.gearshape", title: "Watch a season folder",
        detail:
          "Select a folder and series in Set Up Scan. Choose Watch This Folder from the menu beside Scan Season to scan new files automatically.",
        action: "Set Up Scan"
      ) { s.page = .scan }
    } else {
      VStack(alignment: .leading, spacing: 0) {
        PanelHeader(
          title: "Automatic scans",
          hint:
            "Files are queued after two stable checks, 30 seconds apart. Downloads can use your subtitle allowance. Review the results before renaming."
        ).padding(20)
        List {
          ForEach(s.watches) { job in
            HStack(spacing: 12) {
              JobTitle(job: job)
              Spacer()
              Text("\(job.observed.count) seen").foregroundStyle(.secondary)
              Button("Stop Watching") { s.watches.removeAll { $0.id == job.id } }
            }.padding(.vertical, 6)
          }
        }
        HStack {
          Button("Set Up Another Folder…") { s.resetScan() }
          Spacer()
          Button("View Scan History") { s.page = .history }
        }.padding()
      }
    }
  }
}
struct HistoryView: View {
  @EnvironmentObject var s: Store
  @State var filter = ""
  var body: some View {
    let matches = s.history.filter {
      filter.isEmpty || $0.text("title").localizedCaseInsensitiveContains(filter)
    }
    VStack(spacing: 0) {
      HStack {
        TextField("Filter by series", text: $filter).textFieldStyle(.roundedBorder).frame(
          maxWidth: 300)
        Spacer()
        Button("Recovery…") { s.recoveryOpen = true }
        Button("Show Cache in Finder", systemImage: "folder") {
          NSWorkspace.shared.open(appSupport.appendingPathComponent("work/automatic"))
        }
      }.padding()
      Divider()
      if s.history.isEmpty && s.busy == "history" {
        ProgressView("Loading scans…").frame(maxWidth: .infinity, maxHeight: .infinity)
      } else if s.history.isEmpty {
        EmptyPane(
          icon: "clock.arrow.circlepath", title: "No saved scans",
          detail: "Each scan appears here with its results and a record of any changes you make.",
          action: "Set Up Scan"
        ) { s.page = .scan }
      } else {
        List(matches.indices, id: \.self) { i in
          let h = matches[i]
          let path = h.text("path")
          let fresh = s.fresh.contains(path)
          let journals = h["journals"] as? [String] ?? []
          VStack(alignment: .leading, spacing: 9) {
            HStack(spacing: 12) {
              Image(systemName: fresh ? "list.bullet.clipboard" : "clock").font(.title2)
                .foregroundStyle(fresh ? Color.accentColor : .secondary)
              VStack(alignment: .leading, spacing: 4) {
                Text(h.text("title") + " · Season \(h.int("season"))").font(.headline).lineLimit(1)
                Text(
                  Date(timeIntervalSince1970: h.num("date")).formatted()
                    + " · \(h.int("count")) videos"
                ).foregroundStyle(.secondary).font(.callout)
                if !h.text("folder").isEmpty { FinderLink(path: h.text("folder")) }
              }
              Spacer()
              Button("Reload Matches") { s.openPlan(path) }
                .buttonStyle(.borderedProminent)
                .help("Check saved files and reopen matches for editing without scanning")
              Menu {
                Button("View Original Results") { s.viewSavedResults(path) }
                Button("Set Up Rescan") { s.rescan(path) }
              } label: { Image(systemName: "ellipsis") }
                .menuIndicator(.hidden).fixedSize().accessibilityLabel("Other scan actions")
            }
            ForEach(journals, id: \.self) { j in
              let rename = URL(fileURLWithPath: j).deletingLastPathComponent().lastPathComponent
                .hasPrefix("rename-")
              HStack {
                Button(
                  rename ? "Show Rename Journal" : "Show Recovery Journal", systemImage: "doc.text"
                ) { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: j)]) }
                .buttonStyle(.link).help(j)
                Spacer()
                if rename {
                  Button("Preview Undo…", systemImage: "arrow.uturn.backward") {
                    s.reviewChanges(undo: j, path: path)
                  }
                }
              }.padding(.leading, 36)
            }
          }.padding(.vertical, 9)
        }.disabled(s.active).overlay {
          if matches.isEmpty { ContentUnavailableView.search(text: filter) }
        }
        Divider()
        Text("Reload Matches checks saved files without rescanning. Review and preview changes before renaming.").font(
          .callout
        )
        .foregroundStyle(.secondary).padding()
      }
    }
  }
}
struct Preferences: View {
  @EnvironmentObject var s: Store
  @State var token = ""
  @State var key = ""
  @State var subtitle = ""
  @State var username = ""
  @State var password = ""
  @State var message = ""
  @State var failed = false
  @State var useKey = false
  @State var checked = false
  @AppStorage("notify") var notify = false
  @AppStorage("appearance") var appearance = "System"
  var body: some View {
    TabView(selection: $s.settingsTab) {
      Form {
        Section {
          Picker("Credential", selection: $useKey) {
            Text("Read token").tag(false)
            Text("API key").tag(true)
          }.pickerStyle(.segmented)
          if useKey {
            SecureField("TMDB API key", text: $key)
          } else {
            SecureField("Read access token", text: $token)
          }
          Link(
            "Get TMDB credentials",
            destination: URL(string: "https://www.themoviedb.org/settings/api")!)
        } header: {
          Text("TMDB · Optional for TVmaze unless comparing guides")
        }
        Section {
          SecureField("Application API key", text: $subtitle)
          TextField("Username", text: $username)
          SecureField("Password", text: $password)
          Text("Optional with local subtitles. For a new login, enter all three fields.")
            .foregroundStyle(.secondary)
        } header: {
          Text("OpenSubtitles · Online subtitle downloads")
        }
        Text("Credentials stay in macOS Keychain. Leave fields blank to reuse saved values.")
          .foregroundStyle(.secondary)
        Text("This product uses the TMDB API but is not endorsed or certified by TMDB.").font(
          .caption)
      }.safeAreaInset(edge: .bottom) {
        VStack(spacing: 10) {
          feedback
          HStack {
            Button("Check Keychain") { request("check") }
            Spacer()
            Button("Validate & Save") {
              request(
                "save",
                [
                  "TMDB_TOKEN": useKey ? "" : token, "TMDB_API_KEY": useKey ? key : "",
                  "OPENSUBTITLES_API_KEY": subtitle, "username": username, "password": password,
                ])
            }.buttonStyle(.borderedProminent)
          }.disabled(s.active)
        }.padding().background(.bar)
      }.tabItem { Label("Accounts", systemImage: "key") }.tag(0)
      Form {
        Section("Speech recognition") {
          ModelPicker()
          Text(
            "Smaller models use less storage. Whisper downloads once per model and transcribes audio locally."
          ).foregroundStyle(.secondary)
          LabeledContent(
            "Downloaded models",
            value: checked
              ? (s.models.isEmpty ? "None" : s.models.joined(separator: ", ")) : "Not checked")
          HStack {
            Button("Refresh") { request("models") }.disabled(s.active)
            Spacer()
            if s.busy == "download" {
              Button("Cancel Download") { s.stop() }
            } else {
              Button(s.models.contains(s.job.model) ? "Downloaded" : "Download \(s.job.model)") {
                request("download", ["model": s.job.model])
              }.disabled(s.active || s.models.contains(s.job.model))
            }
          }
          feedback
        }
        Section("OpenSubtitles") {
          LabeledContent("Last reported quota", value: s.quota)
        }
      }.tabItem { Label("Speech & Data", systemImage: "waveform") }.tag(1)
      Form {
        Section("Appearance") {
          Picker("Theme", selection: $appearance) {
            ForEach(["System", "Light", "Dark"], id: \.self) { Text($0) }
          }.pickerStyle(.segmented).onChange(of: appearance) { _, value in setAppearance(value) }
          Toggle("Notify me when a scan finishes", isOn: $notify).onChange(of: notify) { _, on in
            if on {
              Task {
                notify =
                  (try? await UNUserNotificationCenter.current().requestAuthorization(options: [
                    .alert, .sound,
                  ])) ?? false
              }
            }
          }
        }
        Section("Software updates") {
          LabeledContent(
            "Episode Matcher",
            value: Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "")
          Toggle(
            "Automatically check for updates",
            isOn: Binding(
              get: { s.automatic },
              set: {
                s.automatic = $0
                EMSetAutomatic($0 ? 1 : 0)
              }))
          Button("Check for Updates…") { EMCheck() }.disabled(s.active)
        }.disabled(!s.updateReady)
      }.tabItem { Label("General", systemImage: "gearshape") }.tag(2)
      AutomationPane().tabItem { Label("Automation", systemImage: "clock") }.tag(3)
      ServerPane().tabItem { Label("Library", systemImage: "externaldrive") }.tag(4)
    }.formStyle(.grouped).frame(width: 620, height: 560)
      .onChange(of: s.settingsTab) { _, tab in
        message = ""
        if tab == 1 && !checked && !s.active { request("models") }
      }
  }
  @ViewBuilder var feedback: some View {
    if !message.isEmpty {
      HStack {
        if ["download", "save", "check", "models"].contains(s.busy) {
          ProgressView().controlSize(.small)
        }
        Text(message).foregroundStyle(failed ? Color.orange : Color.primary).textSelection(.enabled)
          .fixedSize(horizontal: false, vertical: true)
      }
    }
  }
  func request(_ op: String, _ args: JSON = [:]) {
    failed = false
    message =
      op == "download"
      ? "Downloading \(s.job.model)…" : op == "save" ? "Verifying credentials…" : "Checking…"
    Task {
      do {
        let result = try await s.call(op, args)
        message = result.text("message")
        if let models = result["models"] as? [String] {
          s.models = models
          checked = true
        }
        if op == "save" {
          token = ""
          key = ""
          subtitle = ""
          username = ""
          password = ""
          s.searchIssue = ""
        }
      } catch {
        message = error.localizedDescription
        failed = true
      }
    }
  }
}
@MainActor func setAppearance(_ name: String) {
  NSApp.appearance =
    name == "System" ? nil : NSAppearance(named: name == "Dark" ? .darkAqua : .aqua)
}
