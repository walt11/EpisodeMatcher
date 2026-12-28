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

## Regression checks for 3.6 and later

The native smoke test sends mouse events to the app’s own window. Run it from a logged-in macOS session. It exercises sidebar navigation, Settings, the season grid, duplicate detection, review draft restoration and invalidation, offline queue behavior and diagnostic privacy. It does not click every control.

Starting in 3.6.1 the native test generates a short MKV with silent audio using the bundled FFmpeg. It clicks Play in Review Matches, waits for AVPlayer time to advance, seeks to the match, closes and reopens the preview, changes rows and checks the missing-file error. A successful FFmpeg conversion alone cannot verify playback. Keep the explicit AVKit linker flag in scripts/sparkle.sh. The bundle audit checks for the native framework required when SwiftUI creates the player.

To check an upgrade, pass a previously published worker as the second argument to the packaged smoke test. The test creates synthetic MKVs and a separate home folder, uses the prior version to scan and rename, then checks history, undo and partial-journal recovery with the new version.

```bash
worker=".build/dist/Episode Matcher.app/Contents/MacOS/EpisodeWorker"
.build/venv/bin/python scripts/desktop_smoke.py "$worker" "$PREVIOUS_SIGNED_WORKER"
```

For a cross-volume test, supply two writable test folders on different volumes. The script creates its own temporary files inside each, verifies refusal without opt-in, transfers a video and sidecar, then verifies the restored data.

```bash
.build/venv/bin/python scripts/volume_smoke.py "$FIRST_TEST_FOLDER" "$SECOND_TEST_FOLDER"
```

For integration testing use a disposable TV library. Check same-title shows, renamed films with sidecars, unmounted shares, mounted read-only destinations, an exhausted subtitle quota and playback of ambiguous matches. Test the scheduling hour on AC and battery. Inspect VoiceOver labels and focus order with Full Keyboard Access, and verify a keyboard-only review using Space, Escape and the Scan menu. Server checks should use a dedicated test library and a token with the minimum permissions required. Do not include a token in a command line or in a bug report.

For the multipart regression test, run the following from the project root after building.

```bash
PYTHONPATH=. PATH="$PWD/.build/vendor/media-tools:$PATH" .build/venv/bin/python scripts/multipart_smoke.py
```

The test creates a temporary 43-minute MKV and uses simulated OpenSubtitles responses. It verifies that the two selected references match different halves, that the combined file stays in review, and that a missing selection stops the scan. The native smoke test checks TVmaze defaults, the guide comparison, manual subtitle selection and season isolation.

To check a share that rejects hard links, pass the signed worker and a writable disposable test volume to the following script. A temporary exFAT volume exercises the reserved rename path on macOS. Use a mounted test share for server-specific coverage.

```bash
.build/venv/bin/python scripts/share_smoke.py "$worker" "$TEST_VOLUME"
```

The script creates its own temporary media and isolated scan history. It checks the folder probe, rename, sidecar contents and undo.

For 3.9 or later, the share test also reloads a saved scan after undo, reapplies it and restores both files. On a disposable volume without either exclusive rename or hard links, append the path to the 3.8.2 worker as a third argument. This first creates a failed 3.8.2 batch and verifies that the new worker can retry it using the existing plan without copying the media. Check the rename method in the journal.

For 3.10 or later, set `EM_TEST_TIGHT_VOLUME=1` only with an empty disposable 192 MiB exFAT test volume. The test creates a 112 MiB video fixture, verifies there is insufficient room for a duplicate and compares content hashes after rename and undo. The second pass enables the saved Verified transfer option and checks that same-volume files still use in-place renames.
