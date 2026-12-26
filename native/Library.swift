import SwiftUI
import UserNotifications

struct QueueView: View {
  @EnvironmentObject var s: Store
  var body: some View {
    if s.jobs.isEmpty {
      ContentUnavailableView(
        "Queue is empty", systemImage: "square.stack",
        description: Text("Use Add to Queue for each season. Completed scans appear in History."))
    } else {
      VStack {
        List {
          ForEach(s.jobs) { j in
            HStack {
              Poster(path: j.poster, width: 48, height: 68)
              VStack(alignment: .leading) {
                Text(j.title + " • Season \(j.season)").font(.headline)
                Text(j.folder).foregroundStyle(.secondary)
                if !j.files.isEmpty { Text("\(j.files.count) selected files") }
              }
              Spacer()
              if j.id == s.jobs.first?.id && s.running {
                ProgressView().controlSize(.small)
              } else {
                Button("Remove") { s.jobs.removeAll { $0.id == j.id } }
              }
            }.padding(.vertical, 4)
          }
        }
        HStack {
          Text("Each scan saves a separate plan. Nothing is renamed automatically.")
            .foregroundStyle(.secondary)
          Spacer()
          Button("Run Queue") { s.runQueue() }.buttonStyle(.borderedProminent).disabled(
            s.active || s.running)
        }.padding()
      }
    }
  }
}
struct Watches: View {
  @EnvironmentObject var s: Store
  var body: some View {
    VStack(alignment: .leading, spacing: 12) {
      Text("Watch folders while Episode Matcher is open").font(.title2.bold())
      Text(
        "Add a season from New Scan. Existing and new MKVs are scanned after two stable checks 30 seconds apart. Review completed scans in History. Online lookups may consume subtitle quota."
      ).foregroundStyle(.secondary)
      List {
        ForEach(s.watches) { job in
          HStack {
            VStack(alignment: .leading) {
              Text(job.title + " • Season \(job.season)").font(.headline)
              Text(job.folder)
              Text("\(job.observed.count) files queued since adding this folder").foregroundStyle(
                .secondary)
            }
            Spacer()
            Button("Stop Watching") { s.watches.removeAll { $0.id == job.id } }
          }
        }
      }.overlay {
        if s.watches.isEmpty { ContentUnavailableView("No watched folders", systemImage: "eye") }
      }
      Button("New Scan") { s.page = .scan }
    }.padding(24)
  }
}
struct HistoryView: View {
  @EnvironmentObject var s: Store
  var body: some View {
    VStack {
      HStack {
        Text("Current scans can be approved. Rescan older plans to make changes.").foregroundStyle(
          .secondary)
        Spacer()
        Button("Refresh", systemImage: "arrow.clockwise") { s.refreshHistory() }
        Button("Open Cache") {
          NSWorkspace.shared.open(appSupport.appendingPathComponent("work/automatic"))
        }
      }.padding()
      List(s.history.indices, id: \.self) { i in
        let h = s.history[i]
        VStack(alignment: .leading, spacing: 8) {
          HStack {
            VStack(alignment: .leading) {
              Text(h.text("title") + " • Season \(h.int("season"))").font(.headline)
              Text(
                Date(timeIntervalSince1970: h.num("date")).formatted()
                  + " • \(h.int("count")) videos"
              ).foregroundStyle(.secondary)
            }
            Spacer()
            Button("Review") {
              s.perform("open", ["plan": h.text("path")]) {
                s.display($0, history: !s.fresh.contains(h.text("path")))
              }
            }
            Button("Rescan") {
              s.perform("open", ["plan": h.text("path")]) { result in
                let plan = result.obj("plan")
                let meta = plan.obj("metadata")
                var job = Job()
                job.title = meta.text("show")
                job.showID = meta.int("tmdb_id")
                job.poster = meta.text("poster")
                job.season = meta.int("season")
                job.folder = plan.text("input")
                job.output = plan.text("output")
                s.job = job
                s.query = job.title
                s.page = .scan
              }
            }
          }
          ForEach(h["journals"] as? [String] ?? [], id: \.self) { j in
            HStack {
              let name = URL(fileURLWithPath: j).deletingLastPathComponent().lastPathComponent
              Button("Show " + name + " journal", systemImage: "doc.text") {
                NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: j)])
              }
              if name.hasPrefix("rename-") {
                Button("Preview Undo…") { s.reviewChanges(undo: j, path: h.text("path")) }
              }
            }
          }
        }.padding(.vertical, 7)
      }.overlay {
        if s.history.isEmpty { ContentUnavailableView("No saved scans", systemImage: "clock") }
      }
    }.disabled(s.active)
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
  @AppStorage("notify") var notify = false
  @AppStorage("appearance") var appearance = "System"
  var body: some View {
    TabView {
      Form {
        Section("TMDB") {
          SecureField("Read token", text: $token)
          SecureField("API key instead", text: $key)
        }
        Section("OpenSubtitles") {
          SecureField("Application key", text: $subtitle)
          TextField("Username", text: $username)
          SecureField("Password", text: $password)
        }
        Text(
          "Leave fields blank to reuse saved credentials. Account information is stored in macOS Keychain."
        ).foregroundStyle(.secondary)
        HStack {
          Button("Check Keychain") { request("check") }
          Spacer()
          Button("Validate & Save") {
            request(
              "save",
              [
                "TMDB_TOKEN": token, "TMDB_API_KEY": key, "OPENSUBTITLES_API_KEY": subtitle,
                "username": username, "password": password,
              ])
          }.buttonStyle(.borderedProminent)
        }.disabled(s.active)
        Text(message).textSelection(.enabled)
        Text("This product uses the TMDB API but is not endorsed or certified by TMDB.").font(
          .caption)
      }.tabItem { Label("Accounts", systemImage: "key") }
      Form {
        Section("Local speech recognition") {
          ModelPicker()
          Text(
            "Cached models: "
              + (s.models.isEmpty ? "None detected" : s.models.joined(separator: ", ")))
          HStack {
            Button("Refresh") { request("models") }
            Button("Download Model") { request("download", ["model": s.job.model]) }.disabled(
              s.models.contains(s.job.model))
          }.disabled(s.active)
          if s.busy == "download" { Button("Cancel Download") { s.stop() } }
          Text(message).textSelection(.enabled)
          Text("Whisper models download from Hugging Face. Audio stays on this Mac.").font(.caption)
        }
        Section("Last reported OpenSubtitles quota") { Text(s.quota) }
      }.tabItem { Label("Speech & Data", systemImage: "waveform") }
      Form {
        Picker("Appearance", selection: $appearance) {
          ForEach(["System", "Light", "Dark"], id: \.self) { Text($0) }
        }.onChange(of: appearance) { _, value in setAppearance(value) }
        Toggle("Notify when a scan finishes", isOn: $notify).onChange(of: notify) { _, on in
          if on {
            Task {
              notify =
                (try? await UNUserNotificationCenter.current().requestAuthorization(options: [
                  .alert, .sound,
                ])) ?? false
            }
          }
        }
        Section("Updates") {
          Text(
            "Episode Matcher "
              + (Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? ""))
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
      }.tabItem { Label("General", systemImage: "gearshape") }
    }.formStyle(.grouped).padding().frame(width: 570, height: 570)
  }
  func request(_ op: String, _ args: JSON = [:]) {
    message = "Working…"
    Task {
      do {
        let result = try await s.call(op, args)
        message = result.text("message")
        if let models = result["models"] as? [String] {
          s.models = models
          message = "Model cache refreshed."
        }
        if op == "save" {
          token = ""
          key = ""
          subtitle = ""
          username = ""
          password = ""
        }
      } catch { message = error.localizedDescription }
    }
  }
}
@MainActor func setAppearance(_ name: String) {
  NSApp.appearance =
    name == "System" ? nil : NSAppearance(named: name == "Dark" ? .darkAqua : .aqua)
}
