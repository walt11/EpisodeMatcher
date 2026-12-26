#!/bin/bash
# Build standalone FFmpeg tools from the official, unmodified LGPL source.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd -P)"
VERSION="8.1.4"
VENDOR="$ROOT/.build/vendor"
TOOLS="$VENDOR/media-tools"
ARCHIVE="$VENDOR/ffmpeg-$VERSION.tar.xz"
mkdir -p "$TOOLS"
if [[ "$(uname -s)" != Darwin || "$(uname -m)" != arm64 ]]; then
  echo "An Apple Silicon Mac is required." >&2; exit 1
fi
# Exact sources are included in the disk image for reproducibility/licensing.
# The official release is fetched over HTTPS only; do not accept local mirrors.
if [[ ! -f "$ARCHIVE" ]]; then
  curl --fail --location --proto '=https' --proto-redir '=https' --retry 3 \
    "https://ffmpeg.org/releases/ffmpeg-$VERSION.tar.xz" -o "$ARCHIVE.part"
  mv "$ARCHIVE.part" "$ARCHIVE"
fi
# Verify the official detached PGP signature against the published release
# key fingerprint, in a temporary keyring (never modify the user's keychain).
if ! command -v gpg >/dev/null; then
  echo "Build-only prerequisite missing: brew install gnupg" >&2; exit 1
fi
GPGHOME="$(mktemp -d "$VENDOR/gpg.XXXXXX")"
trap 'rm -rf -- "$GPGHOME"' EXIT
chmod 700 "$GPGHOME"
curl --fail --location --proto '=https' --proto-redir '=https' --retry 3 \
  "https://ffmpeg.org/ffmpeg-devel.asc" -o "$GPGHOME/release-key.asc"
curl --fail --location --proto '=https' --proto-redir '=https' --retry 3 \
  "https://ffmpeg.org/releases/ffmpeg-$VERSION.tar.xz.asc" -o "$ARCHIVE.asc"
gpg --homedir "$GPGHOME" --batch --import "$GPGHOME/release-key.asc"
gpg --homedir "$GPGHOME" --batch --status-fd 1 --verify "$ARCHIVE.asc" "$ARCHIVE" > "$GPGHOME/verify.txt"
grep -q 'VALIDSIG FCF986EA15E6E293A5644F10B4322F04D67658D8 ' "$GPGHOME/verify.txt"
(cd "$VENDOR" && shasum -a 256 "$(basename "$ARCHIVE")" > ffmpeg-source.sha256)
SRC="$VENDOR/ffmpeg-$VERSION"
if [[ -e "$SRC" ]]; then
  # This is a private generated source tree under .build/vendor.
  rm -rf -- "$SRC"
fi
tar -xf "$ARCHIVE" -C "$VENDOR"
# Avoid third-party dynamically linked libraries, GPL and nonfree components.
# Keep native Matroska & audio codecs, text subtitle codecs, and lavfi tests.
cd "$SRC"
export MACOSX_DEPLOYMENT_TARGET=13.0
./configure --disable-autodetect --disable-network --disable-doc \
    --disable-debug --disable-ffplay --disable-shared --enable-static \
    --enable-zlib --enable-bzlib --enable-iconv --extra-ldflags=-liconv \
    --prefix="$VENDOR/install"
make -j "$(sysctl -n hw.logicalcpu)" ffmpeg ffprobe
cp ffmpeg ffprobe "$TOOLS/"
for tool in ffmpeg ffprobe; do
  file "$TOOLS/$tool"
  "$TOOLS/$tool" -version
  # No Homebrew / user filesystem dynamic libraries are permitted.
  if otool -L "$TOOLS/$tool" | tail -n +2 | grep -Ev '^[[:space:]]+(/usr/lib/|/System/Library/|@rpath/|@loader_path/)' | grep -q .; then
    echo "$tool is not self-contained." >&2; exit 1
  fi
  if otool -L "$TOOLS/$tool" | grep -E '@(rpath|loader_path)/'; then
    echo "$tool unexpectedly needs relocatable libraries." >&2; exit 1
  fi
done
