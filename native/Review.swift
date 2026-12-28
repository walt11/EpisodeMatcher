import AVKit
import SwiftUI

enum ReviewFilter: String, CaseIterable {
  case all = "All"
  case pending = "To Review"
  case included = "Included"
  case skipped = "Skipped"
}
struct ReviewView: View {
  @EnvironmentObject var s: Store
  @State private var filter = ReviewFilter.all
  @State private var query = ""
  @State private var naming = false
  @State private var missing = false
  @State private var grid = false
  @State private var selected = Set<Int>()
  @AppStorage("reviewFraction") private var fraction = 0.45
  @State private var initialFraction: Double?
  var inspector: some View { Inspector(row: s.focused) }
  func look(_ items: Set<Int>) {
    if let row = s.rows.first(where: { items.contains($0.int("id")) }) {
      s.quickLook = URL(fileURLWithPath: row.text("source"))
    }
  }
  var visible: [Int] {
    s.reviewOrder.compactMap { row in
      let id = row.int("id")
      let chosen = s.assigned[String(id)] != nil
      let passed = s.skipped.contains(id)
      if !s.historical {
        switch filter {
        case .pending: if chosen || passed { return nil }
        case .included: if !chosen { return nil }
        case .skipped: if !passed { return nil }
        case .all: break
        }
      }
      let text =
        fileName(row.text("source")) + " " + (row.list("candidates").first?.text("title") ?? "")
      return query.isEmpty || text.localizedCaseInsensitiveContains(query) ? id : nil
    }
  }
  var body: some View {
    if s.rows.isEmpty {
      EmptyPane(
        icon: "list.bullet.rectangle", title: "No matches to review yet",
        detail: "Scan a season or open a saved scan from History.", action: "Set Up Scan"
      ) { s.page = .scan }
      .safeAreaInset(edge: .bottom) { Button("Open Scan History") { s.page = .history }.padding() }
    } else {
      VStack(spacing: 0) {
        HStack(spacing: 12) {
          Poster(path: s.meta.text("poster"), width: 36, height: 52)
          VStack(alignment: .leading, spacing: 4) {
            Text(s.meta.text("show") + " · Season \(s.meta.int("season"))").font(.title3.bold())
              .lineLimit(1)
            Text(
              "\(s.rows.count) videos  ·  \(s.scoreCount) high confidence  ·  \(s.plan.int("reference_count")) of \(s.episodes.count) episodes have subtitles"
            ).lineLimit(2).foregroundStyle(.secondary).font(.callout)
          }
          Spacer()
          if !s.historical {
            Button(
              grid ? "Evidence" : "Season Grid",
              systemImage: grid ? "text.quote" : "square.grid.2x2"
            ) { grid.toggle() }.background {
              if s.testing {
                SidebarProbe(name: grid ? "Evidence" : "Grid").allowsHitTesting(false)
              }
            }
            Button("\(s.missing.count) unassigned") { missing.toggle() }.popover(
              isPresented: $missing
            ) {
              VStack(alignment: .leading) {
                Text("Episodes without a selected file").font(.headline)
                if s.missing.isEmpty {
                  Text("Every episode has a file.")
                } else {
                  ScrollView {
                    VStack(alignment: .leading, spacing: 7) {
                      ForEach(s.missing, id: \.self) { number in
                        Text(
                          code(number) + "  "
                            + (s.episodes.first { $0.int("episode") == number }?.text("title") ?? "")
                        )
                      }
                    }
                  }.frame(maxHeight: 300)
                }
              }.padding().frame(width: 300)
            }
          }
          if s.completed.count > 1 {
            Menu("Other Scans") {
              ForEach(s.completed) { item in
                Button(item.job.title + " · S\(item.job.season) · " + fileName(item.job.folder)) {
                  s.openPlan(item.path)
                }
              }
            }.fixedSize().disabled(s.active)
          }
        }.padding(.horizontal, 18).padding(.vertical, 11)
        Divider()
        if !s.reloadNotice.isEmpty && !s.historical {
          HStack {
            Label(s.reloadNotice, systemImage: "clock.arrow.circlepath").font(.callout)
            Spacer()
            if !s.unavailableIDs.isEmpty {
              Button("Show Excluded…") { s.info = "These files are missing, changed or ambiguous. Reconnect the share or check Recovery, then reload again.\n\n" + s.excludedFiles.joined(separator: "\n") }
            }
          }.padding(.horizontal, 16).padding(.vertical, 7).background(.bar)
        }
        let ids = visible
        GeometryReader { bounds in
          HStack(spacing: 0) {
            VStack(spacing: 0) {
              if !s.historical {
                Picker("Show", selection: $filter) {
                  ForEach(ReviewFilter.allCases, id: \.self) { item in
                    Text(item == .pending ? "To Review (\(s.unresolved.count))" : item.rawValue)
                      .tag(item)
                  }
                }.pickerStyle(.segmented).controlSize(.small).labelsHidden().padding(12)
              }
              HStack {
                TextField("Filter by filename or episode title", text: $query).textFieldStyle(
                  .roundedBorder)
                if !query.isEmpty {
                  Button("Clear", systemImage: "xmark.circle.fill") { query = "" }.labelStyle(
                    .iconOnly
                  ).buttonStyle(.plain)
                }
                if !s.historical {
                  Menu {
                    Button("Include High Confidence") {
                      for row in s.rows
                      where row.text("status") == "high" && s.assigned[String(row.int("id"))] == nil
                      {
                        if let number = row.list("candidates").first?.int("episode") {
                          s.select(row, number: number, confirmed: false)
                        }
                      }
                    }
                    Button("Skip Unresolved") { for row in s.unresolved { s.omit(row.int("id")) } }
                    Button("Skip All") { for row in s.rows { s.omit(row.int("id")) } }
                  } label: {
                    Image(systemName: "ellipsis.circle")
                  }.fixedSize().disabled(s.active).accessibilityLabel("Bulk selections")
                }
              }.padding(.horizontal, 12).padding(.bottom, 10).padding(.top, s.historical ? 10 : 0)
              Divider()
              ScrollViewReader { proxy in
                List(selection: $selected) {
                  ForEach(ids, id: \.self) { id in
                    if let row = s.rows.first(where: { $0.int("id") == id }) {
                      MatchLine(row: row).tag(id).id(id)
                        .draggable(s.planSignature + "#" + String(id))
                    }
                  }
                }.listStyle(.inset)
                  .contextMenu(forSelectionType: Int.self) { items in
                    Button("Quick Look") { look(items) }
                    Button("Show in Finder") {
                      NSWorkspace.shared.activateFileViewerSelecting(
                        s.rows.filter { items.contains($0.int("id")) }.map {
                          URL(fileURLWithPath: $0.text("source"))
                        })
                    }
                    if !s.historical {
                      Button("Skip Selected") { for id in items { s.omit(id) } }
                      Button("Include High Confidence") {
                        for row in s.rows
                        where items.contains(row.int("id")) && row.text("status") == "high" {
                          if let n = row.list("candidates").first?.int("episode") {
                            s.select(row, number: n, confirmed: false)
                          }
                        }
                      }
                    }
                  }
                  .onKeyPress(.space) {
                    look(selected)
                    return .handled
                  }
                  .onChange(of: selected) { old, new in
                    if let id = new.subtracting(old).first ?? new.first { s.focus = id }
                  }

                  .onChange(of: ids, initial: true) { _, values in
                    if !values.contains(s.focus), let first = values.first { s.focus = first }
                    selected.formIntersection(values)
                    if values.contains(s.focus) {
                      if !selected.contains(s.focus) { selected = [s.focus] }
                      proxy.scrollTo(s.focus)
                    }
                  }
                  .onChange(of: s.focus) { _, id in
                    if ids.contains(id) {
                      if !selected.contains(id) { selected = [id] }
                      proxy.scrollTo(id)
                    }
                  }
                  .overlay {
                    if ids.isEmpty {
                      EmptyPane(
                        icon: "checkmark.circle",
                        title: filter == .pending && query.isEmpty
                          ? "Review complete" : "No videos in this view",
                        detail: "Change the filter to see the other files.", action: "Show All"
                      ) {
                        filter = .all
                        query = ""
                      }
                    }
                  }
              }
            }.frame(width: max(330, min(bounds.size.width - 360, bounds.size.width * fraction)))
            Divider().frame(width: 9).contentShape(Rectangle()).gesture(
              DragGesture().onChanged { value in
                if initialFraction == nil { initialFraction = fraction }
                fraction = max(
                  0.3,
                  min(
                    0.65,
                    (initialFraction ?? fraction) + value.translation.width / bounds.size.width))
              }.onEnded { _ in initialFraction = nil }
            ).accessibilityLabel("Resize review panes")
            if ids.isEmpty {
              Color(nsColor: .windowBackgroundColor).frame(minWidth: 344)
            } else {
              if grid && !s.historical {
                SeasonGrid(showing: $grid)
              } else {
                inspector.id(s.focus).frame(minWidth: 344, maxWidth: .infinity)
              }
            }
          }
        }
        Divider()
        HStack(spacing: 12) {
          if s.historical {
            Label("Saved scan", systemImage: "clock").foregroundStyle(.secondary)
            Spacer()
            Button("Set Up Rescan") { s.rescan(s.planPath) }
            Button("Reload Matches") { s.openPlan(s.planPath) }.buttonStyle(.borderedProminent)
          } else {
            Button("Naming…", systemImage: "slider.horizontal.3") { naming = true }
            if !s.conflicts.isEmpty {
              Label(
                "Duplicate assignments: " + s.conflicts.sorted().map(code).joined(separator: ", "),
                systemImage: "exclamationmark.triangle.fill"
              ).foregroundStyle(.orange).lineLimit(2)
            } else {
              Text(
                "\(s.assigned.count) of \(s.rows.count) included"
                  + (s.sidecars ? " + sidecars" : "")
              ).foregroundStyle(.secondary)
            }
            Spacer()
            if !s.unresolved.isEmpty {
              Button("Next to Review") {
                filter = .all
                query = ""
                s.nextUndecided(after: s.focus)
              }.help("Jump to an undecided video (⌘])")
            }
            Button("Preview Renames…") { s.reviewChanges() }.buttonStyle(.borderedProminent)
              .disabled(s.assigned.isEmpty || !s.conflicts.isEmpty)
          }
        }.disabled(s.active).padding(14).background(.bar)
      }.sheet(isPresented: $naming) { NamingOptions() }
    }
  }
}
struct MatchLine: View {
  @EnvironmentObject var s: Store
  let row: JSON
  var body: some View {
    let id = row.int("id")
    let number = s.assigned[String(id)]
    let top = row.list("candidates").first
    let high = row.text("status") == "high"
    let conflict = number.map { s.conflicts.contains($0) } ?? false
    let skipped = s.skipped.contains(id)
    let status =
      s.historical
      ? row.text("status").capitalized
      : conflict
        ? "Duplicate"
        : skipped
          ? "Skipped"
          : number == nil
            ? (row.text("confidence").isEmpty ? "Needs review" : row.text("confidence"))
            : s.verified[String(id)] != nil ? "Verified" : "High confidence"
    let match = s.displayedEpisode(row)
    HStack(spacing: 10) {
      if !s.historical {
        if high || number != nil {
          Toggle(
            "Include " + fileName(row.text("source")),
            isOn: Binding(
              get: { number != nil },
              set: { on in
                if !on {
                  s.omit(id)
                } else if let n = top?.int("episode") {
                  s.select(row, number: n, confirmed: false)
                }
              })
          ).labelsHidden().toggleStyle(.checkbox).disabled(s.active)
        } else {
          Button {
            s.focus = id
          } label: {
            Image(systemName: skipped ? "minus.circle" : "questionmark.circle").foregroundStyle(
              skipped ? Color.secondary : .orange)
          }.buttonStyle(.plain).help("Inspect this file before including it")
        }
      }
      VStack(alignment: .leading, spacing: 5) {
        Text(fileName(row.text("source"))).font(.headline).lineLimit(1).truncationMode(.middle)
        if let n = match {
          Text(code(n) + "  " + (s.episodes.first { $0.int("episode") == n }?.text("title") ?? ""))
            .lineLimit(1)
        } else {
          Text("No suggested episode")
        }
        HStack(spacing: 5) {
          Circle().fill(
            conflict ? Color.red : skipped ? .gray : number != nil || high ? .green : .orange
          ).frame(width: 7, height: 7)
          Text(status)
          Spacer()
          if let top, number == nil || number == top.int("episode") {
            Text(String(format: "%.1f", 100 * top.num("score")) + " · " + top.text("method"))
              .monospacedDigit()
          }
        }.font(.caption)
      }
    }.padding(.vertical, 7).help(row.text("source"))
  }
}
struct Inspector: View {
  @EnvironmentObject var s: Store
  let row: JSON
  @State var choice: Int?
  @State var verify = false
  @State var playing = false
  var id: Int { row.int("id") }
  var key: String { String(id) }
  var evidence: JSON { row.obj("evidence") }
  var top: JSON { row.list("candidates").first ?? [:] }
  var ep: JSON { s.episodes.first { $0.int("episode") == (choice ?? top.int("episode")) } ?? [:] }
  var body: some View {
    VStack(spacing: 0) {
      ScrollView {
        VStack(alignment: .leading, spacing: 12) {
          HStack {
            FinderLink(path: row.text("source"))
            Spacer()
            Text(timestamp(row.num("duration_seconds"))).monospacedDigit()
          }
          if playing {
            Clip(
              path: row.text("source"), start: evidence.num("seconds"),
              duration: row.num("duration_seconds"))
          } else {
            Button {
              playing = true
            } label: {
              ZStack {
                Poster(path: ep.text("still"), width: 288, height: 130)
                Image(systemName: "play.circle.fill").font(.system(size: 41)).foregroundStyle(
                  .white
                ).shadow(radius: 5)
              }
            }.buttonStyle(.plain).frame(maxWidth: .infinity).accessibilityLabel(
              "Play video preview"
            ).background { if s.testing { SidebarProbe(name: "Play") } }
          }
          HStack {
            Button(playing ? "Close Preview" : "Play at " + timestamp(evidence.num("seconds"))) {
              playing.toggle()
            }.background { if s.testing { SidebarProbe(name: "ToggleClip") } }
            Spacer()
            Button("Open Original", systemImage: "arrow.up.forward.app") {
              NSWorkspace.shared.open(URL(fileURLWithPath: row.text("source")))
            }
          }
          Divider()
          Text(
            top.isEmpty && choice == nil
              ? "No episode selected"
              : choice == nil || choice == top.int("episode")
                ? "Suggested episode" : "Your selection"
          ).font(.callout).foregroundStyle(.secondary)
          Text(ep.text("title")).font(.title3.bold())
          if !ep.text("air_date").isEmpty || ep.int("runtime") > 0 {
            Text(
              [ep.text("air_date"), ep.int("runtime") > 0 ? "\(ep.int("runtime")) min" : ""].filter
              { !$0.isEmpty }.joined(separator: " · ")
            ).font(.callout).foregroundStyle(.secondary)
          }
          if !ep.text("overview").isEmpty { Text(ep.text("overview")).foregroundStyle(.secondary) }
          if !row.text("combined").isEmpty {
            GroupBox {
              VStack(alignment: .leading, spacing: 5) {
                Label("Possible combined episode", systemImage: "film.stack").bold().foregroundStyle(.orange)
                Text(row.text("combined"))
                Text("Check both halves before assigning a single episode. Skip this file if it contains both parts.").font(.callout)
              }.frame(maxWidth: .infinity, alignment: .leading)
            }
          }
          Label(row.text("reason"), systemImage: "info.circle").fixedSize(
            horizontal: false, vertical: true)
          ForEach(row["signals"] as? [String] ?? [], id: \.self) {
            Text($0).font(.callout).foregroundStyle(.secondary)
          }
          ForEach(row["warnings"] as? [String] ?? [], id: \.self) {
            Text($0).foregroundStyle(.orange)
          }
          if !evidence.isEmpty {
            Divider()
            Text("Dialogue for " + code(top.int("episode"))).font(.headline)
            GroupBox {
              VStack(alignment: .leading, spacing: 7) {
                Text("Video · " + timestamp(evidence.num("seconds"))).font(.caption.bold())
                  .foregroundStyle(.secondary)
                Text(evidence.text("query"))
                Divider()
                Text("Reference · " + top.text("reference")).font(.caption.bold()).foregroundStyle(
                  .secondary)
                Text(evidence.text("reference"))
              }.textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading).padding(5)
            }
          }
          Text("Closest matches").font(.headline)
          ForEach(Array(row.list("candidates").prefix(5).indices), id: \.self) { i in
            let c = row.list("candidates")[i]
            Button {
              choice = c.int("episode")
            } label: {
              HStack {
                Image(systemName: choice == c.int("episode") ? "checkmark.circle.fill" : "circle")
                  .foregroundStyle(.tint)
                Text(code(c.int("episode")) + "  " + c.text("title")).lineLimit(1)
                Spacer()
                Text(String(format: "%.1f", 100 * c.num("score"))).monospacedDigit().bold()
              }.contentShape(Rectangle())
            }.buttonStyle(.plain).help("\(c.int("unique_hits")) phrases unique to this episode")
          }
          Text("Scores measure similarity out of 100.").foregroundStyle(.secondary).font(.caption)
        }.padding(16).frame(maxWidth: .infinity, alignment: .leading)
      }
      if !s.historical {
        Divider()
        VStack(alignment: .leading, spacing: 10) {
          Picker("Episode", selection: $choice) {
            Text("Choose an episode").tag(Int?.none)
            ForEach(Array(s.episodes.enumerated()), id: \.offset) { _, item in
              Text(code(item.int("episode")) + "  " + item.text("title")).tag(
                Optional(item.int("episode")))
            }
          }
          if let assigned = s.assigned[key], assigned != choice {
            Text("Currently included as \(code(assigned)). Approve to change.").font(.caption)
              .foregroundStyle(.orange)
          }
          HStack {
            Button("Skip File") {
              s.omit(id)
              s.nextUndecided(after: id)
            }
            Spacer()
            let already = choice != nil && s.assigned[key] == choice
            Button(
              already
                ? "Included"
                : row.text("status") == "high" && choice == top.int("episode")
                  ? "Include File" : "Verify & Include…"
            ) {
              if row.text("status") == "high" && choice == top.int("episode") {
                approve(false)
              } else {
                verify = true
              }
            }.disabled(choice == nil || already).buttonStyle(.borderedProminent)
          }
        }.padding(14).disabled(s.active)
          .alert("Have you verified this episode?", isPresented: $verify) {
            Button("Cancel", role: .cancel) {}
            Button("I Verified This Match") { approve(true) }
          } message: {
            Text(
              fileName(row.text("source")) + " → " + code(choice ?? 0) + " " + ep.text("title")
                + "\nOnly include this file if you checked it independently.")
          }
      }
    }.background(Color(nsColor: .windowBackgroundColor))
      .onAppear { choice = s.assigned[key] }
  }
  func approve(_ manual: Bool) {
    if let n = choice {
      s.select(row, number: n, confirmed: manual)
      s.nextUndecided(after: id)
    }
  }
}
struct Clip: View {
  let path: String, start: Double, duration: Double
  var matchPosition: Double { min(max(0, start), max(0, duration - 1)) }
  @State var position = 0.0
  @State var player: AVPlayer?
  @State var process: Process?
  @State var file: URL?
  @State var problem = ""
  var body: some View {
    VStack {
      Group {
        if let player {
          VideoPlayer(player: player).background {
            if CommandLine.arguments.contains("--native-test") { PlaybackProbe(player: player) }
          }
        } else if !problem.isEmpty {
          Text(problem).background {
            if CommandLine.arguments.contains("--native-test") {
              SidebarProbe(name: "PreviewError")
            }
          }
        } else {
          ProgressView("Preparing a 45-second preview…")
        }
      }.frame(height: 205)
      HStack {
        Text(timestamp(position)).monospacedDigit()
        Slider(
          value: $position, in: 0...max(1, duration - 1),
          onEditingChanged: { editing in if !editing { play() } })
        Button("Match") {
          position = matchPosition
          play()
        }.background {
          if CommandLine.arguments.contains("--native-test") { SidebarProbe(name: "MatchTime") }
        }
      }
    }.onAppear {
      position = matchPosition
      play()
    }.onDisappear { cleanup() }
  }
  func cleanup() {
    player?.pause()
    player = nil
    if let p = process, p.isRunning { p.terminate() }
    process = nil
    if let file { try? FileManager.default.removeItem(at: file) }
    file = nil
  }
  func play() {
    cleanup()
    problem = ""
    if let free = try? FileManager.default.temporaryDirectory.resourceValues(forKeys: [
      .volumeAvailableCapacityKey
    ]).volumeAvailableCapacity, free < 180_000_000 {
      problem = "Free at least 180 MB to generate a preview."
      return
    }
    let p = Process()
    let target = FileManager.default.temporaryDirectory.appendingPathComponent(
      "EpisodeMatcher-\(UUID()).mov")
    file = target
    process = p
    p.executableURL = mediaTools.appendingPathComponent("ffmpeg")
    p.standardError = FileHandle.nullDevice
    p.arguments = [
      "-nostdin", "-v", "error", "-ss", String(position), "-i", path, "-t", "45", "-map", "0:v:0",
      "-map", "0:a:0?", "-vf", "scale=640:-2,fps=24", "-c:v", "mjpeg", "-q:v", "6", "-c:a", "aac",
      "-ac", "2", target.path,
    ]
    p.terminationHandler = { done in
      DispatchQueue.main.async {
        guard file == target else {
          try? FileManager.default.removeItem(at: target)
          return
        }
        if done.terminationStatus == 0 {
          let av = AVPlayer(url: target)
          player = av
          av.play()
        } else {
          problem = "Preview unavailable. Try Open Original."
        }
      }
    }
    do { try p.run() } catch { problem = error.localizedDescription }
  }
}
