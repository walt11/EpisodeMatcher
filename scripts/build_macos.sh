#!/bin/bash
# Only the developer/build machine uses Python and Homebrew; the resulting
# macOS application bundles its interpreter, GUI, media tools and audio engine.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd -P)"
if [[ "$(uname -s)" != Darwin || "$(uname -m)" != arm64 ]]; then
  echo "Build on a native Apple Silicon Mac (or a macOS arm64 GitHub runner)." >&2
  exit 1
fi
export TMPDIR="$(cd "${TMPDIR:-/tmp}" && pwd -P)"
export PATH="/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
if ! xcode-select -p >/dev/null 2>&1; then
  echo "Install Apple's Command Line Tools on the BUILD Mac: xcode-select --install" >&2
  exit 1
fi
PYTHON="${EPISODE_MATCHER_BUILD_PYTHON:-/opt/homebrew/bin/python3.12}"
if [[ ! -x "$PYTHON" ]] || ! "$PYTHON" -c 'import platform; assert platform.machine()=="arm64"' >/dev/null 2>&1; then
  echo "The build needs native Python 3.12 on Apple Silicon. On the BUILD machine: brew install python@3.12" >&2
  exit 1
fi
mkdir -p "$ROOT/.build" "$ROOT/artifacts"
VENV="$ROOT/.build/venv"
"$PYTHON" -m venv "$VENV"
P="$VENV/bin/python"
"$P" -m pip install --upgrade pip
"$P" -m pip install --only-binary=:all: -r "$ROOT/requirements-build.txt" -c "$ROOT/constraints-arm64.txt"
"$P" -m pip check
bash "$ROOT/scripts/build_ffmpeg.sh"
MEDIA="$ROOT/.build/vendor/media-tools"
export PATH="$MEDIA:$PATH"
"$P" -m unittest discover -s tests -v
"$P" "$ROOT/scripts/create_icon.py" "$ROOT/.build/EpisodeMatcher.iconset"
iconutil -c icns -o "$ROOT/.build/EpisodeMatcher.icns" "$ROOT/.build/EpisodeMatcher.iconset"

# Build an arm64, onedir app bundle. It does not require a Python installation.
"$P" -m PyInstaller --noconfirm --clean --windowed --onedir \
  --name "Episode Matcher" --target-arch arm64 \
  --osx-bundle-identifier local.episodematcher.gui \
  --icon "$ROOT/.build/EpisodeMatcher.icns" \
  --distpath "$ROOT/.build/dist" --workpath "$ROOT/.build/pyinstaller" --specpath "$ROOT/.build" \
  --paths "$ROOT" \
  --add-binary "$MEDIA/ffmpeg:media-tools" \
  --add-binary "$MEDIA/ffprobe:media-tools" \
  --exclude-module tkinter --collect-all faster_whisper --collect-all ctranslate2 \
  --collect-all av --collect-all tokenizers \
  --collect-all huggingface_hub --collect-data certifi \
  --collect-data onnxruntime --collect-binaries onnxruntime \
  --hidden-import keyring.backends.macOS --hidden-import onnxruntime.capi._pybind_state \
  --recursive-copy-metadata faster-whisper --copy-metadata keyring \
  "$ROOT/episode_matcher_gui.py"
APP="$ROOT/.build/dist/Episode Matcher.app"
EXE="$APP/Contents/MacOS/Episode Matcher"
test -x "$EXE"
VERSION=$("$P" -c 'from updates import VERSION; print(VERSION)')
WORKER="$APP/Contents/MacOS/EpisodeWorker"
mv "$EXE" "$WORKER"
bash scripts/sparkle.sh "$APP"
"$P" scripts/configure_bundle.py "$APP"
/usr/bin/plutil -lint "$APP/Contents/Info.plist"
SIGN_ID="${EPISODE_MATCHER_SIGN_ID:--}"
if [[ "$SIGN_ID" == "-" ]]; then
  codesign --force --deep --sign - "$APP"
else
  "$P" scripts/sign_bundle.py "$APP" "$SIGN_ID"
fi
codesign --verify --deep --strict --verbose=2 "$APP"
file "$EXE"
"$P" "$ROOT/scripts/audit_bundle.py" "$APP"
# Verify imports and actual dry-run/selected rename using packaged executable,
# with no access to the developer PATH, Python env or user API credentials.
"$P" "$ROOT/scripts/packaged_smoke.py" "$WORKER" "$MEDIA/ffmpeg"
"$P" scripts/desktop_smoke.py "$WORKER"
"$EXE" --native-test
STAGE="$(mktemp -d "$ROOT/.build/dmg-stage.XXXXXX")"
trap 'rm -rf -- "$STAGE"' EXIT
ditto "$APP" "$STAGE/Episode Matcher.app"
ln -s /Applications "$STAGE/Applications"
mkdir "$STAGE/Third-party notices"
cp "$ROOT/.build/sparkle/LICENSE" "$STAGE/Third-party notices/Sparkle.txt"
cp "$("$PYTHON" -c 'import sysconfig;print(sysconfig.get_path("stdlib"))')/LICENSE.txt" "$STAGE/Third-party notices/Python.txt"
cp "$ROOT"/.build/vendor/ffmpeg-*.tar.xz "$STAGE/Third-party notices/"
cp "$ROOT/.build/vendor/ffmpeg-source.sha256" "$STAGE/Third-party notices/"
cp "$ROOT"/.build/vendor/ffmpeg-*.tar.xz.asc "$STAGE/Third-party notices/"
cp "$ROOT"/.build/vendor/ffmpeg-*/COPYING.LGPLv2.1 "$STAGE/Third-party notices/FFmpeg-LGPLv2.1.txt"
cp "$ROOT/scripts/build_ffmpeg.sh" "$STAGE/Third-party notices/"
"$P" -m pip freeze > "$STAGE/Third-party notices/python-dependency-versions.txt"
"$P" "$ROOT/scripts/collect_licenses.py" "$STAGE/Third-party notices/python-licenses"
cp "$ROOT/INSTALL.txt" "$STAGE/"
DMG="$ROOT/artifacts/EpisodeMatcher-${VERSION}-macOS-arm64.dmg"
hdiutil create -ov -volname "Episode Matcher" -srcfolder "$STAGE" -format UDZO "$DMG"
if [[ "$SIGN_ID" != "-" ]]; then
  codesign --force --timestamp --sign "$SIGN_ID" "$DMG"
  codesign --verify --verbose "$DMG"
fi
"$P" scripts/verify_image.py "$DMG"
(cd "$ROOT/artifacts" && shasum -a 256 "$(basename "$DMG")" > "$(basename "$DMG").sha256")
echo "Verified disk image: $DMG"
