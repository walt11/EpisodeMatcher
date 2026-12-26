# Episode Matcher

[**Download for Mac**](https://github.com/walt11/EpisodeMatcher/releases/latest) · Apple Silicon · macOS 26 or later

Episode Matcher identifies TV episodes ripped with MakeMKV by comparing dialogue against episode subtitles. Review the proposed Plex filenames and approve exactly which videos to rename. The app can rename files in place or organize them under a Plex TV folder on the same volume.

## Install

1. Download the **.dmg** from [GitHub Releases](https://github.com/walt11/EpisodeMatcher/releases/latest).
2. Open it and drag **Episode Matcher** to **Applications**. Quit an older copy before replacing it.
3. Launch the installed app. Python, FFmpeg and the local speech engine are included.

**Upgrading from 2.0.x?** Install 2.1.0 or later manually once. Future releases appear under **Episode Matcher → Check for Updates…**. Automatic checks run daily while the app is open. Toggle them in the same menu. Sparkle checks signed release information from GitHub and verifies the download. You choose when to install.

## Match a season

1. Open **Settings**. Enter a [TMDB](https://www.themoviedb.org/settings/api) read token or API key. For online reference downloads, add your [OpenSubtitles](https://www.opensubtitles.com/) API key and login. Leave the account fields empty to reuse an existing saved login. **Check Keychain** tests access with a temporary item.
2. In **New Scan**, enter a series title and optional year. Choose **Find Series**, confirm the result and set the season. You can use a cached series by typing `tmdb:123` with its actual ID.
3. Drop a season folder or selected MKVs from one directory. Leave the TV root blank to rename in place. **Test Folders** checks volume compatibility by creating and removing a temporary file and hard link.
4. Expand **Matching options** for local subtitle import, up to three reference versions per episode, speech mode, model and device. Choose **Local only** to avoid subtitle downloads. Each new online reference may consume quota.
5. Choose **Scan Season** or queue multiple seasons. Scans never rename videos. **History** lists completed plans. Current-session scans are actionable until applied. Reopen older plans for review and rescan to make changes.
6. In **Review**, compare scores, competing matches and dialogue snippets. A score is a heuristic. Use **Play Match** to watch the matching section. Drag the time slider to generate a new 45-second preview, or choose **Open Original** for full playback in your preferred player.
7. Uncertain rows start skipped. Approve an episode only after checking it. Choose **Naming** to adjust Plex or Jellyfin filenames and optionally include sidecars. Select **Review Renames** to see exact paths and confirm.

For example, a confirmed match for `D1_t03.mkv` might become `Example Series (2020) - S01E02 - The Crossing.mkv`.

## Naming and recovery

- The filename pattern supports `{show}`, `{code}` and `{title}`. Keep the episode code. DVD order is optional. For a three-episode disc with broadcast episode 2 first, use `2,1,3`. Matching remains based on dialogue. The order affects output numbering only.
- Sidecar handling is opt-in. Matching filenames such as `D1_t03.en.srt` retain their language suffix. Review every proposed path before confirming. Files stay on the same volume, which must support hard links.
- **History → Preview Undo** reverses completed moves after checking fingerprints and collisions. Partial operations require journal inspection and a fresh scan. The app never overwrites a destination.
- Intro and credit filtering uses timing. Extra audio windows help distinguish ambiguous matches. Possible bonus or combined files are flagged heuristically. Verify these manually. The app does not split videos.

## Queue and automation

Use **Add to Queue** for each season, then **Run Queue**. Pause and resume an active scan. After interruption, resume the saved queue to reuse completed file results when the files, settings and references still match. A rename is never replayed automatically.

**Watch Folder** monitors one configured season while the app is running. It includes existing files and checks for stable size and modification time every 30 seconds when idle. An unchanged file can still be an unfinished rip. Wait for MakeMKV to finish and inspect the results. Watched scans can use API quota. They never rename automatically. Remove a watch to stop monitoring.

**Settings → Speech & Data** lists cached models after Refresh and can download the selected model ahead of time. The sidebar shows the last remaining quota reported by OpenSubtitles with its timestamp. Enable completion notifications or choose a color scheme in **General**.

## Privacy and storage

- Videos and speech recognition stay on your Mac. Series searches and artwork requests contact TMDB. Online reference lookups contact OpenSubtitles and may use your download allowance. Use only references you have permission to access.
- The first audio scan downloads the selected Whisper model from Hugging Face. Auto mode tries Apple Metal and falls back to CPU. Embedded text subtitles are preferred. Image subtitles need audio matching.
- Saved credentials use macOS Keychain. Update checks contact GitHub. Turning off automatic checks leaves manual checks available.
- Finder → Go → Go to Folder opens `~/Library/Application Support/Episode Matcher/work/automatic/`. Season metadata, references, plans and journals persist across upgrades. Keep plans and journals private because they contain local paths and short dialogue excerpts. Queue and watch settings persist in user defaults.
- Enable the import option to reuse missing metadata and references from `~/Desktop/episode-matcher`. For another cache, copy only the corresponding `season.json` and authorized `refs-en` files into `tmdb-<id>/season-<nn>/` under that folder. Preserve newer files. Local subtitle references need an episode code such as `S01E02.srt`.

This product uses the TMDB API but is not endorsed or certified by TMDB.

## Development

See [Building and publishing](RELEASING.md) for the native ARM64 build, automated tests, Apple notarization and signed Sparkle update workflow. The desktop app uses SwiftUI, AVKit, a Python worker, an Objective-C Sparkle bridge, FFmpeg and faster-whisper. The matching engine and saved plan format remain at 1.3.0.

The installer includes third-party notices and FFmpeg source. The earlier 2.x interface used Tcl/Tk.
