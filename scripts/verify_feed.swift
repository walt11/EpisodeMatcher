import Foundation
import CryptoKit

let args = CommandLine.arguments
let feed = try Data(contentsOf: URL(fileURLWithPath: args[1]))
let image = try Data(contentsOf: URL(fileURLWithPath: args[2]), options: .mappedIfSafe)
let key = try Curve25519.Signing.PublicKey(rawRepresentation: Data(base64Encoded: args[3])!)
let xml = String(decoding: feed, as: UTF8.self)
func field(_ prefix: String) -> String {
    let suffix = xml.components(separatedBy: prefix)
    precondition(suffix.count == 2)
    return String(suffix[1].prefix { !$0.isWhitespace && $0 != "\"" })
}
let length = Int(field("length: "))!
precondition(length == xml.components(separatedBy: "<!-- sparkle-signatures:")[0].utf8.count)
precondition(key.isValidSignature(Data(base64Encoded: field("edSignature: "))!, for: feed.prefix(length)))
precondition(Int(field("length=\"")) == image.count)
precondition(key.isValidSignature(Data(base64Encoded: field("sparkle:edSignature=\""))!, for: image))
print("Verified signed appcast and disk image.")
