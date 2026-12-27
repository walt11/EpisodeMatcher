import SwiftUI
import UniformTypeIdentifiers

extension Store {
  var diagnostics: JSON {
    // Deliberately omit all free-form text, paths, media, credentials and server addresses.
    let bundle = Bundle.main
    return [
      "version": bundle.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "",
      "build": bundle.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "",
      "system": ProcessInfo.processInfo.operatingSystemVersionString,
      "cores": ProcessInfo.processInfo.processorCount,
      "memoryGB": ProcessInfo.processInfo.physicalMemory / 1_000_000_000,
      "queue": jobs.count, "failed": jobs.filter { $0.failure != nil }.count,
      "watches": watches.count, "interrupted": unfinished.count, "history": history.count,
      "videos": rows.count, "high": scoreCount, "duplicates": conflicts.count,
      "unresolved": unresolved.count, "updatesReady": updateReady,
      "workerPresent": FileManager.default.isExecutableFile(atPath: worker.path),
      "ffmpegPresent": FileManager.default.isExecutableFile(
        atPath: mediaTools.appendingPathComponent("ffmpeg").path),
      "operations": operationCounts, "failures": failureCounts,
    ]
  }
  func exportDiagnostics() {
    let panel = NSSavePanel()
    panel.allowedContentTypes = [.json]
    panel.nameFieldStringValue = "Episode Matcher Diagnostics.json"
    panel.message =
      "Save system details and counts only. Excludes logs, names, paths, media, server addresses and credentials."
    if panel.runModal() == .OK, let target = panel.url {
      do {
        try JSONSerialization.data(
          withJSONObject: diagnostics, options: [.prettyPrinted, .sortedKeys]
        ).write(to: target, options: .atomic)
      } catch { self.error = "Could not write diagnostics." }
    }
  }
}
