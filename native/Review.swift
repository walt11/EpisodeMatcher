import AVKit
import SwiftUI

struct ReviewView: View {
  @EnvironmentObject var s: Store
  @State var customize = false
  var body: some View {
    if s.rows.isEmpty {
      ContentUnavailableView(
        "No scan selected", systemImage: "film.stack",
        description: Text("Scan a season or choose a previous scan in History."))
    } else {
      VStack(spacing: 0) {
        HStack(spacing: 14) {
          Poster(path: s.meta.text("poster"), width: 44, height: 65)
          VStack(alignment: .leading, spacing: 5) {
            Text(s.meta.text("show") + "  •  Season \(s.meta.int("season"))").font(.title2.bold())
            Text(
              "\(s.rows.count) videos    \(s.scoreCount) high confidence    \(s.plan.int("reference_count")) of \(s.episodes.count) references"
            )
            Text(
              s.missing.isEmpty
                ? "Every episode assigned"
                : "Unassigned: " + s.missing.map(code).joined(separator: ", ")
            ).lineLimit(2).foregroundStyle(.secondary)
          }
          Spacer()
          if s.historical { Text("Read only").foregroundStyle(.secondary) }
        }.padding()
        Divider()
        HSplitView {
          List(selection: Binding<Int?>(get: { s.focus }, set: { s.focus = $0 ?? s.focus })) {
            ForEach(s.rows.indices, id: \.self) { i in
              let row = s.rows[i]
              let rid = row.int("id")
              let best = row.list("candidates").first ?? [:]
              let status = row.text("status")
              VStack(alignment: .leading, spacing: 7) {
                HStack {
                  Image(
                    systemName: s.assigned[String(rid)] == nil ? "circle" : "checkmark.circle.fill")
                  Text(fileName(row.text("source"))).lineLimit(1).truncationMode(.middle).font(
                    .headline)
                  Spacer()
                  if let n = s.assigned[String(rid)] { Text(code(n)).monospacedDigit() }
                }
                Text(code(best.int("episode")) + "  " + best.text("title")).lineLimit(1)
                HStack {
                  Circle().fill(
                    status == "high"
                      ? Color.green : status == "review" ? Color.orange : Color.secondary
                  ).frame(width: 8, height: 8)
                  Text(status.capitalized)
                  Spacer()
                  Text(
                    String(format: "%.1f", 100 * best.num("score")) + " • " + best.text("method")
                  ).monospacedDigit()
                }.font(.caption)
              }.padding(.vertical, 6).tag(rid)
            }
          }.frame(minWidth: 270, idealWidth: 340)
          Inspector(row: s.focused).id(s.focus).frame(minWidth: 420, maxWidth: .infinity)
        }
        Divider()
        if !s.historical {
          if customize {
            HStack {
              Picker("Format", selection: $s.pattern) {
                Text("Plex").tag(defaultPattern)
                Text("Jellyfin").tag("{show} {code} {title}")
                Text("Short").tag("{code} - {title}")
                if ![defaultPattern, "{show} {code} {title}", "{code} - {title}"].contains(
                  s.pattern)
                {
                  Text("Custom").tag(s.pattern)
                }
              }.frame(width: 170)
              TextField("{show} - {code} - {title}", text: $s.pattern)
              TextField("DVD order, e.g. 2,1,3", text: $s.dvd).frame(width: 185)
            }.textFieldStyle(.roundedBorder).padding(.horizontal).padding(.top)
            Text(
              "Leave DVD order blank for broadcast numbers. Otherwise list every broadcast episode in disc order. The first entry becomes E01."
            ).font(.caption).foregroundStyle(.secondary).padding(.top, 4)
          }
          HStack {
            Button("Naming", systemImage: "slider.horizontal.3") { customize.toggle() }
            Toggle("Include sidecars", isOn: $s.sidecars)
            Spacer()
            Button("Skip All") {
              s.assigned = [:]
              s.verified = [:]
            }
            Button("Review \(s.assigned.count) Renames…") { s.reviewChanges() }.buttonStyle(
              .borderedProminent
            ).disabled(s.assigned.isEmpty)
          }.padding().disabled(s.active)
        } else {
          Text("Scan again to create a fresh rename plan.").padding()
        }
      }
    }
  }
}
struct Inspector: View {
  @EnvironmentObject var s: Store
  let row: JSON
  @State var choice: Int?
  @State var verify = false
  @State var playing = false
  var key: String { String(row.int("id")) }
  var evidence: JSON { row.obj("evidence") }
  var top: JSON { row.list("candidates").first ?? [:] }
  var ep: JSON { s.episodes.first { $0.int("episode") == choice ?? top.int("episode") } ?? [:] }
  var body: some View {
    VStack(spacing: 0) {
      ScrollView {
        VStack(alignment: .leading, spacing: 12) {
          if playing {
            Clip(
              path: row.text("source"), start: evidence.num("seconds"),
              duration: row.num("duration_seconds"))
          } else {
            Button {
              playing = true
            } label: {
              Poster(path: ep.text("still"), width: 342, height: 162)
                .overlay(
                  Image(systemName: "play.circle.fill").font(.system(size: 46)).foregroundStyle(
                    .white
                  ).shadow(radius: 5))
            }.buttonStyle(.plain).frame(maxWidth: .infinity)
          }
          HStack {
            Button(
              playing ? "Close Preview" : "Play Match at " + timestamp(evidence.num("seconds"))
            ) { playing.toggle() }
            Button("Open Original") {
              NSWorkspace.shared.open(URL(fileURLWithPath: row.text("source")))
            }
            Spacer()
            Text(timestamp(row.num("duration_seconds"))).monospacedDigit()
          }
          Text(ep.text("title")).font(.title2.bold())
          if !ep.text("overview").isEmpty { Text(ep.text("overview")).foregroundStyle(.secondary) }
          Label(row.text("reason"), systemImage: "info.circle")
          ForEach(row["warnings"] as? [String] ?? [], id: \.self) {
            Text($0).foregroundStyle(.orange)
          }
          if !evidence.isEmpty {
            Divider()
            Text("Dialogue evidence • " + code(top.int("episode"))).font(.headline)
            Text("Video • " + timestamp(evidence.num("seconds"))).foregroundStyle(.secondary).font(
              .caption)
            Text(evidence.text("query"))
            Text("Reference • " + top.text("reference")).foregroundStyle(.secondary).font(.caption)
            Text(evidence.text("reference"))
          }
          Divider()
          Text("Closest matches").font(.headline)
          ForEach(Array(row.list("candidates").prefix(5).indices), id: \.self) { i in
            let c = row.list("candidates")[i]
            HStack {
              Text(code(c.int("episode")) + "  " + c.text("title")).lineLimit(1)
              Spacer()
              Text("\(c.int("unique_hits")) unique").foregroundStyle(.secondary)
              Text(String(format: "%.1f", 100 * c.num("score"))).monospacedDigit().bold()
            }
          }
          Text("Scores measure dialogue similarity, not probability.").foregroundStyle(.secondary)
            .font(.caption)
          Text(row.text("source")).font(.caption).textSelection(.enabled)
        }.padding()
      }
      if !s.historical {
        Divider()
        VStack {
          Picker("Assign", selection: $choice) {
            Text("Choose an episode").tag(Int?.none)
            ForEach(s.episodes.indices, id: \.self) { i in
              let item = s.episodes[i]
              Text(code(item.int("episode")) + "  " + item.text("title")).tag(
                Optional(item.int("episode")))
            }
          }
          HStack {
            Button("Skip") {
              s.assigned[key] = nil
              s.verified[key] = nil
              choice = nil
            }
            Spacer()
            Button("Approve") {
              if row.text("status") == "high" && choice == top.int("episode") {
                approve()
              } else {
                verify = true
              }
            }
            .disabled(choice == nil).buttonStyle(.borderedProminent)
          }
        }.padding().disabled(s.active)
          .alert("Have you verified this episode?", isPresented: $verify) {
            Button("Cancel", role: .cancel) {}
            Button("I Verified This Match") { approve() }
          } message: {
            Text(fileName(row.text("source")) + " → " + code(choice ?? 0) + " " + ep.text("title"))
          }
      }
    }.onAppear { choice = s.assigned[key] }
  }
  func approve() {
    s.assigned[key] = choice
    s.verified[key] = choice
  }
}

struct Clip: View {
  let path: String, start: Double, duration: Double
  @State var position = 0.0
  @State var player: AVPlayer?
  @State var process: Process?
  @State var file: URL?
  @State var problem = ""
  var body: some View {
    VStack {
      Group {
        if let player {
          VideoPlayer(player: player)
        } else if !problem.isEmpty {
          Text(problem)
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
          position = start
          play()
        }
      }
    }.onAppear {
      position = min(start, max(0, duration - 1))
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

struct Confirmation: View {
  @EnvironmentObject var s: Store
  var body: some View {
    let undo = !s.pending.text("undo").isEmpty
    let actions = s.preview.list("actions")
    VStack(alignment: .leading, spacing: 16) {
      Text(undo ? "Undo these changes?" : "Confirm \(actions.count) file operations").font(
        .title2.bold())
      Text("Review every path. Existing files will never be overwritten.")
      List(actions.indices, id: \.self) { i in
        VStack(alignment: .leading, spacing: 5) {
          Text(actions[i].text("source")).foregroundStyle(.secondary)
          Text("→ " + actions[i].text("destination")).bold()
        }.textSelection(.enabled).padding(.vertical, 5)
      }
      HStack {
        Button("Cancel") { s.confirm = false }.keyboardShortcut(.cancelAction)
        Spacer()
        Button(undo ? "Restore Original Names" : "Rename Files") { s.execute() }.disabled(s.active)
      }
    }.padding(22).frame(width: 790, height: 500)
  }
}
