import IOKit.ps
import SwiftUI

struct AutomationPane: View {
  @EnvironmentObject var s: Store
  @AppStorage("threads") var threads = 4
  @AppStorage("probes") var probes = 2
  @AppStorage("unplugged") var battery = false
  @AppStorage("awake") var awake = false
  @AppStorage("schedule") var schedule = false
  @AppStorage("hour") var hour = 2
  @AppStorage("menu") var menu = false
  @AppStorage("settle") var settle = 120
  @AppStorage("waitForRip") var waitForRip = true
  @AppStorage("primaryKey") var key = "r"
  @AppStorage("scanProcessor") var processor = "default"
  var body: some View {
    Form {
      Section("Background work") {
        Toggle("Show Episode Matcher in the menu bar", isOn: $menu)
        Toggle("Run the saved queue daily while the app is open", isOn: $schedule)
        Stepper(String(format: "Start at %02d:00 local time", hour), value: $hour, in: 0...23)
          .disabled(!schedule)
        Toggle("Wait while MakeMKV is open before scanning watched folders", isOn: $waitForRip)
        Stepper("Stable file time · \(settle) seconds", value: $settle, in: 60...900, step: 30)
        Text(
          "Leave MakeMKV closed after ripping. Watched folders never rename files automatically."
        ).font(.caption)
      }
      Section("Resources") {
        Toggle("Pause scans on battery power", isOn: $battery)
        Toggle("Prevent idle sleep during scans", isOn: $awake)
        Stepper("Speech CPU threads · \(threads)", value: $threads, in: 1...16)
        Stepper("Concurrent video probes · \(probes)", value: $probes, in: 1...4)
        Picker("Speech processor override", selection: $processor) {
          Text("Per scan").tag("default")
          Text("CPU only").tag("cpu")
          Text("Prefer Metal").tag("mps")
        }
        Text("One season runs at a time. Reduce concurrent probes for slower network drives.").font(
          .caption)
      }
      Section("Shortcuts") {
        Picker("Scan season", selection: $key) {
          Text("⌘R").tag("r")
          Text("⌘J").tag("j")
          Text("⌘K").tag("k")
        }
      }
      Button("Export Diagnostics…") { s.exportDiagnostics() }
    }
  }
}

struct ServerPane: View {
  @EnvironmentObject var s: Store
  @AppStorage("serverKind") var kind = "Plex"
  @AppStorage("serverURL") var url = ""
  @AppStorage("section") var section = ""
  @AppStorage("compareServer") var compare = false
  @AppStorage("refreshServer") var refresh = false
  @State var token = ""
  @State var message = ""
  var body: some View {
    Form {
      Section("Media library") {
        Picker("Server", selection: $kind) {
          Text("Plex").tag("Plex")
          Text("Jellyfin").tag("Jellyfin")
        }
        TextField("HTTPS server URL", text: $url)
        TextField(kind == "Plex" ? "TV library number" : "Parent ID (optional)", text: $section)
        SecureField("Server token", text: $token)
        Text(
          "Use a trusted HTTPS endpoint. Tokens are saved in Keychain for this server and library. Leave blank to reuse a saved token."
        ).font(.caption)
        Button("Test & Save") {
          var request = s.server
          request["token"] = token
          token = ""
          message = "Reading episode inventory…"
          Task {
            do {
              _ = try await s.call("inventory", request)
              message = "Connected. Credentials available in Keychain."
            } catch { message = error.localizedDescription }
          }
        }.disabled(s.active || url.isEmpty)
        Text(message).foregroundStyle(.secondary)
      }
      Section("After connection") {
        Toggle("Check for existing episodes before renaming", isOn: $compare)
        Toggle("Refresh the library after file changes", isOn: $refresh)
        Text(
          "Checks compare series title, broadcast season and episode number. Check remakes and custom ordering manually. Jellyfin refresh scans all libraries."
        ).font(.caption)
      }
    }.onChange(of: kind) { reset() }.onChange(of: url) { reset() }.onChange(of: section) { reset() }
  }
  func reset() {
    token = ""
    message = ""
    compare = false
    refresh = false
  }
}

extension Store {
  var server: JSON {
    let d = UserDefaults.standard
    return [
      "kind": d.string(forKey: "serverKind") ?? "Plex", "url": d.string(forKey: "serverURL") ?? "",
      "section": d.string(forKey: "section") ?? "",
    ]
  }
  var batteryHold: Bool {
    guard UserDefaults.standard.bool(forKey: "unplugged"),
      let power = IOPSCopyPowerSourcesInfo()?.takeRetainedValue()
    else { return false }
    return IOPSGetProvidingPowerSourceType(power)?.takeUnretainedValue() as String?
      == "Battery Power"
  }
  func automationTick() {
    if isScan {
      if batteryHold && !paused {
        pause()
        powerPaused = true
      }
      if !batteryHold && powerPaused && paused {
        pause()
        powerPaused = false
      }
    }
    guard !active, !running, !confirm, !batteryHold, !jobs.isEmpty else { return }
    let defaults = UserDefaults.standard
    let now = Date()
    let today = Calendar.current.startOfDay(for: now)
    if defaults.bool(forKey: "schedule"),
      Calendar.current.component(.hour, from: now)
        == (defaults.object(forKey: "hour") as? Int ?? 2),
      defaults.object(forKey: "lastRun") as? Date != today
    {
      defaults.set(today, forKey: "lastRun")
      runQueue(background: true)
    }
  }
  func compareLibrary(_ result: JSON) async -> JSON {
    var preview = result
    guard UserDefaults.standard.bool(forKey: "compareServer"), !testing else { return preview }
    var request = server
    request["title"] = meta.text("show")
    request["season"] = meta.int("season")
    do {
      let response = try await call("inventory", request)
      let existing = Set(response["episodes"] as? [Int] ?? [])
      let common = existing.intersection(assigned.values).sorted()
      let missing = Set(episodes.map { $0.int("episode") }).subtracting(existing).sorted()
      preview["serverSummary"] =
        "Already present among selections · "
        + (common.isEmpty ? "None" : common.map(code).joined(separator: ", "))
        + "\nMissing from server · "
        + (missing.isEmpty ? "None" : missing.map(code).joined(separator: ", "))
      preview["caution"] = !common.isEmpty
    } catch {
      preview["serverSummary"] = "Server comparison unavailable. Check the library manually."
      preview["caution"] = true
    }
    return preview
  }
}
struct MenuStatus: View {
  @EnvironmentObject var s: Store
  @Environment(\.openWindow) var open
  var body: some View {
    Text(s.status)
    Button("Open Episode Matcher") {
      open(id: "main")
      NSApp.activate()
    }
    Button("Run Queue") { s.runQueue(background: true) }.disabled(s.jobs.isEmpty || s.active)
    if s.isScan { Button(s.paused ? "Resume" : "Pause") { s.pause() } }
  }
}
