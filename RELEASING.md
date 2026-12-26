# Building and releasing Episode Matcher

Build on Apple Silicon with macOS 26, Xcode Command Line Tools and Homebrew. The GUI and installer run independently of Homebrew after packaging.

## Build locally

Install the tools once with `brew install python@3.12 gnupg`. Run `bash scripts/build_macos.sh` from the project root. A clean build verifies the FFmpeg release signature, compiles FFmpeg and FFprobe, tests the source, compiles the SwiftUI interface and packages the Python worker, embeds Sparkle, checks the bundle and exercises a selected-only rename using synthetic MKVs. The default ad-hoc signature is for development. The manual GitHub Actions workflow produces a development artifact.

To repeat source tests after building, run

```bash
PATH="$PWD/.build/vendor/media-tools:$PATH" .build/venv/bin/python -m unittest discover -s tests -v
```

Optional checks on the packaged app use a temporary Keychain entry and a generated speech sample. The second downloads Whisper weights.

```bash
exe=".build/dist/Episode Matcher.app/Contents/MacOS/EpisodeWorker"
"$exe" --check-keychain
HF_HOME="$PWD/.build/audio-cache" .build/venv/bin/python scripts/audio_smoke.py "$exe"
```

## Publish a stable release

1. Increase both VERSION and BUILD in updates.py. Keep the bundle ID and update key stable. Commit the reviewed source and push main. Do not commit API credentials, signing keys, media, caches or test plans.
2. On the signing Mac, set EPISODE_MATCHER_SIGN_ID to the Developer ID Application identity. Run the full build again. Review test results, installation and signature validation.
3. Submit the exact signed DMG to Apple using an authorized notarytool Keychain profile. Wait for Accepted. Staple the ticket before generating the checksum or feed.
4. Run the preparation script. It checks Gatekeeper, the app identity, version and public key, and signs the DMG enclosure and feed with Sparkle. Allow the signing tools access to the EpisodeMatcher update key in Keychain when prompted. Keep the private key out of GitHub.
5. Attach the final DMG, checksum and appcast.xml to **one** stable release with a version-specific tag. The app reads the latest stable release's appcast.xml. Preview the draft before publishing and verify the public feed afterwards.

```bash
version=$(.build/venv/bin/python -c 'from updates import VERSION; print(VERSION)')
image="artifacts/EpisodeMatcher-$version-macOS-arm64.dmg"
xcrun notarytool submit "$image" --keychain-profile "$NOTARY_PROFILE" --wait
# Continue only after Apple accepts the submission.
xcrun stapler staple "$image"
bash scripts/prepare_release.sh
gh release create "v$version" "$image" "$image.sha256" artifacts/appcast.xml \
  --target "$(git rev-parse HEAD)" --draft --title "Episode Matcher $version" --generate-notes
# After reviewing the draft
gh release edit "v$version" --draft=false --latest
".build/dist/Episode Matcher.app/Contents/MacOS/Episode Matcher" --check-updates
```

Never edit the signed XML or replace an existing published binary. Issue a new build with a higher version. Forks should use their own identifiers, update signing key, feed URL and signing team. The public key and feed settings are in scripts/configure_bundle.py.
