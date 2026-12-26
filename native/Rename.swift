import SwiftUI

struct NamingOptions: View {
  @EnvironmentObject var s: Store
  @Environment(\.dismiss) var dismiss
  @State var format = defaultPattern
  @State var dvd = ""
  @State var sidecars = false
  let formats = ["Plex", "Jellyfin", "Short"]
  let templates = [defaultPattern, "{show} {code} {title}", "{code} - {title}"]
  var example: String {
    let ep = s.episodes.first ?? [:]
    let year = s.meta.text("year")
    return format.replacingOccurrences(
      of: "{show}", with: s.meta.text("show") + (year.isEmpty ? "" : " (\(year))")
    )
    .replacingOccurrences(of: "{title}", with: ep.text("title")).replacingOccurrences(
      of: "{code}", with: String(format: "S%02dE%02d", s.meta.int("season"), ep.int("episode")))
      + ".mkv"
  }
  var validOrder: Bool {
    if dvd.trimmingCharacters(in: .whitespaces).isEmpty { return true }
    return dvd.components(separatedBy: ",").map {
      Int($0.trimmingCharacters(in: .whitespaces)) ?? -1
    }.sorted() == s.episodes.map { $0.int("episode") }.sorted()
  }
  var body: some View {
    VStack(alignment: .leading, spacing: 16) {
      PanelHeader(
        title: "File naming",
        hint:
          "These options affect the filenames in this scan. You’ll see every change before it’s applied."
      )
      Picker(
        "Preset",
        selection: Binding(
          get: { templates.firstIndex(of: format) ?? 3 },
          set: { if $0 < 3 { format = templates[$0] } })
      ) {
        ForEach(formats.indices, id: \.self) { i in Text(formats[i]).tag(i) }
        if !templates.contains(format) { Text("Custom").tag(3) }
      }.pickerStyle(.segmented)
      TextField("Filename pattern", text: $format).textFieldStyle(.roundedBorder)
      Text("Use {show}, {code} and {title}. Keep {code} in the pattern.").foregroundStyle(
        .secondary)
      GroupBox {
        Label(example, systemImage: "film").lineLimit(2).frame(
          maxWidth: .infinity, alignment: .leading
        ).padding(6)
      }
      Divider()
      Toggle("Rename related subtitles, artwork and metadata", isOn: $sidecars)
      Text(
        "Only files with the same base name are included. Language suffixes such as .en.srt are preserved."
      ).font(.callout).foregroundStyle(.secondary)
      TextField("DVD order (optional)", text: $dvd).textFieldStyle(.roundedBorder)
      Text(
        "Leave blank for broadcast order. To number by disc order, list all \(s.episodes.count) episode numbers separated by commas. The first becomes E01."
      ).foregroundStyle(validOrder ? Color.secondary : .orange)
      HStack {
        Button("Cancel") { dismiss() }.keyboardShortcut(.cancelAction)
        Spacer()
        Button("Use These Options") {
          s.pattern = format
          s.sidecars = sidecars
          s.dvd = dvd
          dismiss()
        }.buttonStyle(.borderedProminent)
          .disabled(!format.contains("{code}") || !validOrder)
      }
    }.padding(22).frame(width: 550).fixedSize(horizontal: false, vertical: true)
      .onAppear {
        format = s.pattern
        sidecars = s.sidecars
        dvd = s.dvd
      }
  }
}
struct Confirmation: View {
  @EnvironmentObject var s: Store
  var body: some View {
    let undo = !s.pending.text("undo").isEmpty
    let actions = s.preview.list("actions")
    let changes = actions.filter { $0.text("source") != $0.text("destination") }.count
    VStack(alignment: .leading, spacing: 14) {
      PanelHeader(
        title: undo ? "Restore original filenames" : "Preview renames",
        hint: "\(changes) files will change. Existing files won’t be overwritten.")
      if !undo && s.assigned.count < s.rows.count {
        Label(
          "\(s.rows.count-s.assigned.count) videos are excluded and will stay untouched.",
          systemImage: "minus.circle"
        ).foregroundStyle(.secondary)
      }
      List(actions.indices, id: \.self) { i in
        let from = actions[i].text("source")
        let to = actions[i].text("destination")
        VStack(alignment: .leading, spacing: 8) {
          pathLine("From", from, false)
          pathLine(from == to ? "Same" : "To", to, true)
        }.textSelection(.enabled).padding(.vertical, 8)
      }.listStyle(.bordered(alternatesRowBackgrounds: true))
      HStack {
        Button(undo ? "Cancel" : "Back to Review") { s.confirm = false }.keyboardShortcut(
          .cancelAction)
        Spacer()
        Button(undo ? "Restore \(changes) Files" : "Rename \(changes) Files") { s.execute() }
          .disabled(s.active || changes == 0).buttonStyle(.borderedProminent)
      }.controlSize(.large)
    }.padding(22).frame(width: 765, height: 510)
  }
  func pathLine(_ title: String, _ path: String, _ new: Bool) -> some View {
    HStack(alignment: .firstTextBaseline) {
      Text(title).font(.callout).foregroundStyle(.secondary).frame(width: 52, alignment: .leading)
      VStack(alignment: .leading, spacing: 2) {
        Text(fileName(path)).fontWeight(new ? .semibold : .regular)
        Text(path).font(.caption).foregroundStyle(.secondary).fixedSize(
          horizontal: false, vertical: true)
      }
    }
  }
}
