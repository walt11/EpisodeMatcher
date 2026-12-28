import CryptoKit
import SwiftUI

private struct SavedReviews: Codable {
  let paths: Set<String>
  let drafts: [String: ReviewDraft]
}
extension Store {
  static func transient(_ message: String) -> Bool {
    [
      "timeout", "timed out", "connection", "temporarily unavailable", "offline", "HTTP 503",
      "HTTP 502", "HTTP 504",
    ].contains { message.localizedCaseInsensitiveContains($0) }
  }
  static func signature(_ plan: JSON) -> String {
    guard let data = try? JSONSerialization.data(withJSONObject: plan, options: .sortedKeys) else {
      return ""
    }
    return Data(SHA256.hash(data: data)).base64EncodedString()
  }
  var reviewsURL: URL { testReviewsURL ?? appSupport.appendingPathComponent("reviews-v1.json") }
  func persistReview() {
    guard !historical, fresh.contains(planPath), !planSignature.isEmpty else { return }
    drafts[planPath] = ReviewDraft(store: self)
    saveReviews()
  }
  func saveReviews() {
    guard !testing || testReviewsURL != nil else { return }
    do {
      try FileManager.default.createDirectory(
        at: reviewsURL.deletingLastPathComponent(), withIntermediateDirectories: true)
      try JSONEncoder().encode(SavedReviews(paths: fresh, drafts: drafts)).write(
        to: reviewsURL, options: .atomic)
    } catch { self.error = "Unable to save review choices. Check available storage." }
  }
  func restoreReviews() {
    guard FileManager.default.fileExists(atPath: reviewsURL.path) else { return }
    do {
      let saved = try JSONDecoder().decode(SavedReviews.self, from: Data(contentsOf: reviewsURL))
      fresh = saved.paths.filter { FileManager.default.fileExists(atPath: $0) }
      drafts = saved.drafts.filter { FileManager.default.fileExists(atPath: $0.key) }
    } catch {
      try? FileManager.default.copyItem(
        at: reviewsURL, to: reviewsURL.appendingPathExtension(UUID().uuidString))
      self.error = "Saved reviews could not be read. Use Reload Matches in Scan History."
    }
  }
  var unfinished: [(String, String)] {
    history.flatMap { item in
      (item["interrupted"] as? [String] ?? []).map { (item.text("path"), $0) }
    }
  }
}
struct RecoveryCenter: View {
  @EnvironmentObject var s: Store
  var body: some View {
    VStack(alignment: .leading, spacing: 14) {
      Text("Recovery").font(.title)
      Text(
        "Review interrupted renames and undos. Only moves with a verified destination and absent original can be reversed. Inspect ambiguous pairs in Finder before rescanning."
      )
      if s.unfinished.isEmpty { Text("No interrupted operations detected.") }
      List(Array(s.unfinished.enumerated()), id: \.offset) { _, entry in
        VStack(alignment: .leading) {
          Text(entry.1).font(.caption).textSelection(.enabled)
          HStack {
            Button(s.dismissedJournals.contains(entry.1) ? "Remind Again" : "Dismiss Reminder") {
              if !s.dismissedJournals.insert(entry.1).inserted {
                s.dismissedJournals.remove(entry.1)
              }
            }
            Button("Show Journal") {
              NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: entry.1)])
            }
            Button("Preview Rollback…") {
              s.recoveryOpen = false
              s.reviewChanges(undo: entry.1, path: entry.0, recover: true)
            }.disabled(s.active)
          }
        }
      }
      HStack {
        Button("Scan History") {
          s.recoveryOpen = false
          s.page = .history
        }
        Spacer()
        Button("Close") { s.recoveryOpen = false }.keyboardShortcut(.cancelAction)
      }
    }.padding(22).frame(width: 640, height: 420)
  }
}
