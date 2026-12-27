import SwiftUI

struct SeasonKey: Hashable {
  let show, season: Int
  let maze: Bool
  init(_ job: Job) {
    show = job.showID
    season = job.season
    maze = job.maze == true
  }
  var provider: String { maze ? "TVmaze" : "TMDB" }
  var request: JSON { ["showID": show, "season": season, "maze": maze] }
  var valid: Bool { show > 0 && (0...999).contains(season) }
}

struct ScanWorkspace: View {
  @EnvironmentObject var s: Store
  @State private var episodes = false
  var body: some View {
    let key = SeasonKey(s.job)
    VStack(spacing: 0) {
      if key.valid {
        HStack {
          Picker("Show", selection: $episodes) {
            Text("Videos (\(s.inventory.count))").tag(false)
            Text("Episode Guide").tag(true)
          }.labelsHidden().pickerStyle(.segmented).frame(maxWidth: 290)
          Spacer()
          if episodes && s.job.folder.isEmpty {
            Button("Add Videos…") { s.browse() }.controlSize(.small)
          }
        }.padding(.horizontal, 16).padding(.vertical, 10)
        Divider()
      }
      if key.valid && episodes {
        SeasonGuide(key: key).id(key)
      } else if s.job.folder.isEmpty {
        DropZone()
      } else {
        FileBrowser()
      }
    }.frame(maxWidth: .infinity, maxHeight: .infinity)
      .onChange(of: key, initial: true) { old, new in
        episodes = new.valid && (old != new || s.job.folder.isEmpty)
      }
      .onChange(of: s.job.folder) { _, path in if !path.isEmpty { episodes = false } }
  }
}

private struct GuideSelection: Identifiable { let id: Int }

struct SeasonGuide: View {
  @EnvironmentObject var s: Store
  let key: SeasonKey
  @State private var result = JSON()
  @State private var error = ""
  @State private var filter = ""
  @State private var comparison: GuideSelection?
  @State private var refreshing = false
  @State private var revision = 0
  var episodes: [JSON] { result.obj("metadata").list("episodes") }
  var filtered: [JSON] {
    let term = filter.trimmingCharacters(in: .whitespacesAndNewlines)
    return episodes.filter { ep in
      term.isEmpty
        || [ep.text("title"), ep.text("code"), ep.text("air_date"), ep.text("overview")].contains {
          $0.localizedCaseInsensitiveContains(term)
        }
    }
  }
  var body: some View {
    VStack(alignment: .leading, spacing: 10) {
      HStack {
        VStack(alignment: .leading, spacing: 3) {
          Text(s.job.title).font(.title2.bold()).lineLimit(1)
          Text(
            "\(key.provider) · Season \(key.season)"
              + (episodes.isEmpty ? "" : " · \(episodes.count) episodes")
          ).foregroundStyle(.secondary)
        }
        Spacer()
        Button("Refresh", systemImage: "arrow.clockwise") { revision += 1 }.disabled(
          refreshing || s.active
        ).help("Refresh season details from " + key.provider)
      }.padding(.horizontal, 16).padding(.top, 6)
      if !result.text("warning").isEmpty {
        Text(result.text("warning")).foregroundStyle(.orange).padding(.horizontal)
      }
      if !episodes.isEmpty {
        TextField("Filter by title, episode code, date or description", text: $filter)
          .textFieldStyle(.roundedBorder).padding(.horizontal, 16)
        Divider()
        ScrollView {
          LazyVStack(alignment: .leading, spacing: 14) {
            ForEach(Array(filtered.enumerated()), id: \.offset) { _, ep in
              GuideEpisode(ep: ep, maze: key.maze) {
                comparison = GuideSelection(id: ep.int("episode"))
              }.id(ep.int("episode"))
              Divider()
            }
          }.padding(.horizontal, 16).padding(.vertical, 4)
        }.overlay { if filtered.isEmpty { ContentUnavailableView.search(text: filter) } }
      } else if !error.isEmpty {
        EmptyPane(
          icon: "exclamationmark.triangle", title: "Episode details unavailable", detail: error,
          action: "Try Again"
        ) { revision += 1 }
      } else {
        ProgressView(
          s.active && s.busy != "season" ? "Waiting for the current task…" : "Loading episodes…"
        ).frame(maxWidth: .infinity, maxHeight: .infinity)
      }
    }.frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
      .task(id: revision) { await load() }
      .onDisappear { if s.busy == "season" { s.stop() } }
      .sheet(item: $comparison) { choice in
        SubtitleComparison(key: key, episodes: episodes, selected: choice.id)
      }
  }
  @MainActor func load() async {
    refreshing = true
    defer { refreshing = false }
    error = ""
    do {
      try await Task.sleep(for: .milliseconds(450))
      while s.active || s.running { try await Task.sleep(for: .milliseconds(250)) }
      try Task.checkCancellation()
      guard SeasonKey(s.job) == key else { return }
      if s.testing {
        result = s.guideFixture
        return
      }
      var q = key.request
      q["refresh"] = revision > 0
      let reply = try await s.call("season", q)
      if !Task.isCancelled && SeasonKey(s.job) == key { result = reply }
    } catch {
      if !Task.isCancelled {
        if episodes.isEmpty {
          self.error = error.localizedDescription
        } else {
          result["warning"] = error.localizedDescription
        }
      }
    }
  }
}

struct GuideEpisode: View {
  @EnvironmentObject var s: Store
  let ep: JSON
  let maze: Bool
  let compare: () -> Void
  var body: some View {
    VStack(alignment: .leading, spacing: 7) {
      HStack(alignment: .top, spacing: 12) {
        if !ep.text("still").isEmpty { Poster(path: ep.text("still"), width: 88, height: 53) }
        VStack(alignment: .leading, spacing: 4) {
          HStack {
            Text(ep.text("code")).font(.system(.callout, design: .monospaced).bold())
              .foregroundStyle(.tint)
            if ep.int("part") > 0 {
              Text("Part \(ep.int("part"))").font(.caption.bold()).padding(.horizontal, 7).padding(
                .vertical, 2
              ).background(.tint.opacity(0.13), in: Capsule())
            }
          }
          Text(ep.text("title")).font(.headline).textSelection(.enabled)
          Text(
            [ep.text("air_date"), ep.int("runtime") > 0 ? "\(ep.int("runtime")) min" : ""].filter {
              !$0.isEmpty
            }.joined(separator: "  ·  ")
          ).foregroundStyle(.secondary).font(.callout)
        }
      }
      if !ep.text("overview").isEmpty {
        Text(ep.text("overview")).fixedSize(horizontal: false, vertical: true).textSelection(
          .enabled)
      }
      if let group = ep["related"] as? [Int] {
        Label("Related listings · " + group.map(code).joined(separator: ", "), systemImage: "link")
          .font(.callout).foregroundStyle(.orange)
      }
      CachedReferences(ep: ep)
      if !maze {
        Button("Compare OpenSubtitles…", systemImage: "captions.bubble") { compare() }.buttonStyle(
          .link
        )
        .help("Search listings without downloading subtitles").background {
          if s.testing { SidebarProbe(name: "Compare-" + ep.text("code")).allowsHitTesting(false) }
        }
      }
    }.frame(maxWidth: .infinity, alignment: .leading)
  }
}

struct CachedReferences: View {
  let ep: JSON
  var body: some View {
    ForEach(Array(ep.list("subtitles").enumerated()), id: \.offset) { _, ref in
      Text(
        "Cached · " + ref.text("name")
          + (ref.int("end") > 0 ? " · Last cue " + timestamp(ref.num("end")) : "")
      )
      .font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
    }
  }
}

struct SubtitleComparison: View {
  @EnvironmentObject var s: Store
  @Environment(\.dismiss) var dismiss
  let key: SeasonKey
  let episodes: [JSON]
  let selected: Int
  @State private var response = JSON()
  @State private var error = ""
  @State private var revision = 0
  @State private var filter = ""
  @State private var part = ""
  var labels: [String] { Set(response.list("entries").map { $0.text("part") }).sorted() }
  var related: [JSON] {
    let target = episodes.first { $0.int("episode") == selected }
    let ids = target?["related"] as? [Int] ?? [selected]
    return episodes.filter { ids.contains($0.int("episode")) }
  }
  var matches: [JSON] {
    response.list("entries").filter { item in
      guard part.isEmpty || item.text("part") == part else { return false }
      return filter.isEmpty
        || [item.text("title"), item.text("file"), item.text("release"), item.text("part")].contains
        { $0.localizedCaseInsensitiveContains(filter) }
    }
  }
  var body: some View {
    VStack(alignment: .leading, spacing: 12) {
      Text("Compare subtitle listings").font(.title2.bold())
      Text(
        "A title without a part number can refer to either part or a combined broadcast. Compare the release name and episode codes. Provider numbering can differ."
      ).fixedSize(horizontal: false, vertical: true)
      Divider()
      HStack(alignment: .top, spacing: 16) {
        VStack(alignment: .leading) {
          Text("TMDB · Season \(key.season)").font(.headline)
          ScrollView {
            VStack(alignment: .leading, spacing: 10) {
              ForEach(Array(related.enumerated()), id: \.offset) { _, ep in
                GuideEpisode(ep: ep, maze: true) {}
                Divider()
              }
            }
          }
        }.frame(width: 280)
        Divider()
        VStack(alignment: .leading, spacing: 8) {
          HStack {
            Text("OpenSubtitles · English").font(.headline)
            Spacer()
            Button("Retry") { revision += 1 }.disabled(s.active)
          }
          if !error.isEmpty {
            Text(error).foregroundStyle(.orange)
          } else if response.isEmpty {
            ProgressView("Looking up listings…")
          } else {
            if response["partial"] as? Bool == true {
              Text("Only some searches completed.").foregroundStyle(.orange)
            }
            if labels.count > 1 {
              Picker("Part label", selection: $part) {
                Text("All listings").tag("")
                ForEach(labels, id: \.self) { name in
                  Text(
                    name + " ("
                      + String(response.list("entries").filter { $0.text("part") == name }.count)
                      + ")"
                  ).tag(name)
                }
              }
            }
            TextField("Filter by part, title or release", text: $filter).textFieldStyle(
              .roundedBorder)
            if matches.isEmpty { Text("No matching listings found.").foregroundStyle(.secondary) }
            ScrollView {
              LazyVStack(alignment: .leading, spacing: 10) {
                ForEach(Array(matches.enumerated()), id: \.offset) { _, row in
                  VStack(alignment: .leading, spacing: 5) {
                    HStack {
                      Text("Episode " + row.text("episode")).font(.callout).foregroundStyle(
                        .secondary)
                      Text(row.text("part")).font(.callout.bold()).foregroundStyle(
                        row.text("part").hasPrefix("Part ")
                          && row.text("part") != "Part unspecified"
                          ? Color.accentColor : Color.orange)
                    }
                    Text(row.text("title")).font(.headline)
                    if !row.text("release").isEmpty {
                      Text(row.text("release")).fixedSize(horizontal: false, vertical: true)
                    }
                    Text(row.text("file") + " · File ID " + String(row.int("id"))).font(.caption)
                      .foregroundStyle(.secondary)
                  }.textSelection(.enabled)
                  Divider()
                }
              }
            }
          }
        }.frame(maxWidth: .infinity, alignment: .leading)
      }
      Divider()
      HStack {
        Text(
          "Top search results only. Viewing listings won’t download files or change scan choices."
        ).font(.caption).foregroundStyle(.secondary)
        Spacer()
        Button("Done") { dismiss() }.keyboardShortcut(.cancelAction).background {
          if s.testing && !matches.isEmpty {
            SidebarProbe(name: "CloseComparison").allowsHitTesting(false)
          }
        }
      }
    }.padding(20).frame(width: 790, height: 540)
      .onDisappear { if s.busy == "listings" { s.stop() } }
      .task(id: revision) {
        error = ""
        response = [:]
        part = ""
        do {
          while s.active { try await Task.sleep(for: .milliseconds(200)) }
          try Task.checkCancellation()
          if s.testing {
            response = s.listingFixture
            return
          }
          var q = key.request
          q["episode"] = selected
          response = try await s.call("listings", q)
        } catch { self.error = error.localizedDescription }
      }
  }
}
