#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
vendor="$PWD/.build/sparkle"
mkdir -p "$vendor"
archive="$vendor/sparkle.tar.xz"
if [[ ! -f "$archive" ]]; then
  curl -fsSL --proto '=https' --proto-redir '=https' --retry 3 \
    https://github.com/sparkle-project/Sparkle/releases/download/2.11.1/Sparkle-2.11.1.tar.xz -o "$archive.tmp"
  mv "$archive.tmp" "$archive"
fi
echo "d1ab0b72bb04127d1bc3c530a65521a69399149c772d18937e4b5a18a73ade98  $archive" | shasum -a 256 -c -
tar -xf "$archive" -C "$vendor"
frameworks="$1/Contents/Frameworks"
ditto "$vendor/Sparkle.framework" "$frameworks/Sparkle.framework"
xcrun clang -fobjc-arc -fmodules -arch arm64 -mmacosx-version-min=26.0 -c \
  -F"$vendor" native/Updates.m -o "$vendor/Updates.o"
# SwiftUI VideoPlayer needs AVPlayerView at runtime. Retain AVKit even if
# the compiler emits direct references only to the SwiftUI overlay.
xcrun swiftc -swift-version 5 -O -target arm64-apple-macosx26.0 -parse-as-library \
  -import-objc-header native/Updates.h -F"$vendor" -framework Sparkle -Xlinker -needed_framework -Xlinker AVKit \
  -Xlinker -rpath -Xlinker @executable_path/../Frameworks \
  native/*.swift "$vendor/Updates.o" -o "$1/Contents/MacOS/Episode Matcher"
