import QuickLook
import SwiftUI

struct Dashboard: View {
  @EnvironmentObject var s: Store
  @Environment(\.openSettings) var settings
  var body: some View {
    ScrollView {
      VStack(alignment: .leading, spacing: 18) {
        HStack {
          Text("Library overview").font(.largeTitle.bold())
          Spacer()
          Button("Set Up Scan", systemImage: "plus") { s.page = .scan }.buttonStyle(
            .borderedProminent)
        }
        HStack(spacing: 12) {
          card("Queued", s.jobs.count, .queue, "square.stack")
          card("To review", s.unresolved.count, .review, "checklist")
          card("Unassigned", s.missing.count, .review, "rectangle.dashed")
          card("Conflicts", s.conflicts.count, .review, "exclamationmark.triangle")
        }
        if !s.rows.isEmpty {
          Text(
            "Review counts for " + s.meta.text("show") + " · Season " + String(s.meta.int("season"))
          ).font(.caption).foregroundStyle(.secondary)
        }
        if s.isScan {
          GroupBox {
            VStack(alignment: .leading) {
              ProgressView(value: s.progress)
              Text(s.status)
              if let start = s.scanStart, s.progress > 0, !s.paused {
                Text(
                  "Estimated finish "
                    + start.addingTimeInterval(Date().timeIntervalSince(start) / s.progress)
                    .formatted(date: .omitted, time: .shortened))
              }
            }.padding(8)
          }
        }
        if !s.unfinished.isEmpty {
          Button("Review interrupted file operations…") { s.recoveryOpen = true }
        }
        HStack {
          Text("Recent scans").font(.title2.bold())
          Spacer()
          Button("All History") { s.page = .history }
        }
        if s.history.isEmpty { Text("New scans will appear here.").foregroundStyle(.secondary) }
        ForEach(Array(s.history.prefix(5).enumerated()), id: \.offset) { _, entry in
          HStack {
            Image(systemName: "tv")
            Text(entry.text("title") + " · S" + String(entry.int("season"))).lineLimit(1)
            Spacer()
            Text(
              Date(timeIntervalSince1970: entry.num("date")).formatted(
                date: .abbreviated, time: .shortened)
            ).foregroundStyle(.secondary)
            Button(s.fresh.contains(entry.text("path")) ? "Resume" : "View") {
              s.openPlan(entry.text("path"))
            }.disabled(s.active)
          }
        }
        Divider()
        Text("System & services").font(.title2.bold())
        LabeledContent("OpenSubtitles quota", value: s.quota)
        LabeledContent("Last series lookup", value: s.lookupStatus)
        if let free = try? FileManager.default.homeDirectoryForCurrentUser.resourceValues(forKeys: [
          .volumeAvailableCapacityKey
        ]).volumeAvailableCapacity {
          LabeledContent(
            "Free on this Mac",
            value: ByteCountFormatter.string(fromByteCount: Int64(free), countStyle: .file))
        }
        ForEach(s.favorites, id: \.self) { path in
          HStack {
            Button(fileName(path)) { s.accept([URL(fileURLWithPath: path)]) }.help(path)
            Spacer()
            Button("Forget") { s.favorites.removeAll { $0 == path } }
          }
        }
        ForEach(s.watches) { job in
          LabeledContent(job.title, value: s.volumeState[job.folder] ?? "Waiting for folder check")
        }
        HStack {
          Button("Accounts…") {
            s.settingsTab = 0
            settings()
          }
          Button("Automation…") {
            s.settingsTab = 3
            settings()
          }
          Button("Getting Started…") { s.welcome = true }
          Spacer()
          Button("Export Diagnostics…") { s.exportDiagnostics() }
        }
      }.padding(24)
    }
  }
  func card(_ title: String, _ value: Int, _ page: Page, _ icon: String) -> some View {
    Button {
      s.page = page
    } label: {
      VStack(alignment: .leading, spacing: 8) {
        Label(title, systemImage: icon).foregroundStyle(.secondary)
        Text(String(value)).font(.title.bold().monospacedDigit())
      }.padding(14).frame(maxWidth: .infinity, alignment: .leading)
        .background(.quaternary, in: RoundedRectangle(cornerRadius: 12)).contentShape(Rectangle())
    }.buttonStyle(.plain)
  }
}
struct Welcome: View {
  @EnvironmentObject var s: Store
  @Environment(\.openSettings) var settings
  var body: some View {
    VStack(alignment: .leading, spacing: 18) {
      Text("Match your first season").font(.largeTitle.bold())
      Label("Find a series with TMDB or use TVmaze with local subtitles.", systemImage: "1.circle")
      Label("Drop one season folder and uncheck any unwanted files.", systemImage: "2.circle")
      Label("Scan, check uncertain matches, then preview the filenames.", systemImage: "3.circle")
      Text("Your videos stay on this Mac or your connected drives. You decide when files move.")
        .foregroundStyle(.secondary)
      HStack {
        Button("Set Up Accounts…") {
          finish()
          s.settingsTab = 0
          settings()
        }
        Spacer()
        Button("Choose Videos") {
          finish()
          s.page = .scan
        }.keyboardShortcut(.defaultAction)
      }
    }.padding(26).frame(width: 510)
  }
  func finish() {
    UserDefaults.standard.set(true, forKey: "introduced")
    s.welcome = false
  }
}
struct SeasonGrid: View {
  @EnvironmentObject var s: Store
  @Binding var showing: Bool
  @State var proposal: (Int, Int)?
  var body: some View {
    ScrollView {
      VStack(alignment: .leading, spacing: 12) {
        Text("Season assignments").font(.title2.bold())
        Text(
          "Select a file and click an episode, or drag the file to a card. Each assignment requires confirmation."
        ).foregroundStyle(.secondary)
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 154))], spacing: 10) {
          ForEach(Array(s.episodes.enumerated()), id: \.offset) { _, ep in
            let n = ep.int("episode")
            let files = s.rows.filter { s.assigned[String($0.int("id"))] == n }
            Button {
              propose(s.focus, n)
            } label: {
              VStack(alignment: .leading, spacing: 5) {
                HStack {
                  Text(code(n)).font(.headline)
                  Spacer()
                  Image(
                    systemName: files.isEmpty
                      ? "circle.dashed"
                      : files.count > 1 ? "exclamationmark.triangle" : "checkmark.circle.fill"
                  )
                  .foregroundStyle(
                    files.isEmpty ? Color.secondary : files.count > 1 ? Color.orange : Color.green)
                }
                Text(ep.text("title")).lineLimit(2)
                Text(
                  files.isEmpty
                    ? "Unassigned"
                    : files.map { fileName($0.text("source")) }.joined(separator: ", ")
                ).font(.caption).foregroundStyle(.secondary).lineLimit(2)
              }.padding(10).frame(maxWidth: .infinity, minHeight: 100, alignment: .topLeading)
                .background(.quaternary, in: RoundedRectangle(cornerRadius: 9)).contentShape(
                  Rectangle())
            }.buttonStyle(.plain).dropDestination(for: String.self) { items, _ in
              guard items.count == 1, let text = items.first, text.hasPrefix(s.planSignature + "#"),
                let id = Int(text.dropFirst(s.planSignature.count + 1))
              else { return false }
              propose(id, n)
              return true
            }
          }
        }
        Button("Back to Evidence") { showing = false }
      }.padding()
    }.alert(
      "Verify assignment?",
      isPresented: Binding(get: { proposal != nil }, set: { if !$0 { proposal = nil } }),
      presenting: proposal
    ) { pair in
      Button("Cancel", role: .cancel) {}
      Button("I Verified This Match") {
        if let row = s.rows.first(where: { $0.int("id") == pair.0 }) {
          s.select(row, number: pair.1, confirmed: true)
        }
      }
    } message: { pair in
      Text(
        fileName(s.rows.first(where: { $0.int("id") == pair.0 })?.text("source") ?? "") + " → "
          + code(pair.1)
          + "\nConfirm only after checking the episode. Duplicate assignments block renaming.")
    }
  }
  func propose(_ id: Int, _ n: Int) {
    if !s.historical && !s.active && s.rows.contains(where: { $0.int("id") == id }) {
      proposal = (id, n)
    }
  }
}
