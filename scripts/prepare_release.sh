#!/bin/bash
# Run after Apple accepts the signed release and its ticket is stapled.
set -euo pipefail
cd "$(dirname "$0")/.."
P=.build/venv/bin/python
version=$("$P" -c 'from updates import VERSION; print(VERSION)')
build=$("$P" -c 'from updates import BUILD; print(BUILD)')
name="EpisodeMatcher-$version-macOS-arm64.dmg"
image="artifacts/$name"
tools=.build/sparkle/bin
codesign --verify --strict --verbose "$image"
xcrun stapler validate "$image"
spctl --assess --type open --context context:primary-signature -vv "$image"
"$P" scripts/verify_image.py "$image"
mount=$(mktemp -d)
hdiutil attach -readonly -nobrowse -mountpoint "$mount" "$image"
trap 'hdiutil detach "$mount"; rmdir "$mount"' EXIT
app="$mount/Episode Matcher.app"
plist="$app/Contents/Info.plist"
codesign --verify --deep --strict -R '=anchor apple generic and identifier "local.episodematcher.gui" and certificate leaf[subject.OU] = "76BJCJ4Q7X" and certificate leaf[field.1.2.840.113635.100.6.1.13] exists' "$app"
spctl --assess --type execute -vv "$app"
test "$(plutil -extract CFBundleVersion raw "$plist")" = "$build"
test "$(plutil -extract CFBundleShortVersionString raw "$plist")" = "$version"
test "$(plutil -extract SUPublicEDKey raw "$plist")" = "$("$tools/generate_keys" --account EpisodeMatcher -p)"
test "$(readlink "$mount/Applications")" = /Applications
hdiutil detach "$mount"
trap - EXIT
rmdir "$mount"
out=$(mktemp -d .build/feed.XXXXXX)
trap 'rm -rf "$out"' EXIT
cp "$image" "$out/$name"
"$tools/generate_appcast" --account EpisodeMatcher --maximum-deltas 0 \
    --download-url-prefix "https://github.com/walt11/EpisodeMatcher/releases/download/v$version/" "$out"
"$tools/sign_update" --account EpisodeMatcher --verify "$out/appcast.xml"
cp "$out/appcast.xml" artifacts/appcast.xml
(cd artifacts && shasum -a 256 "$name" > "$name.sha256")
xcrun swift scripts/verify_feed.swift artifacts/appcast.xml "$image" "$("$tools/generate_keys" --account EpisodeMatcher -p)"
