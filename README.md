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
2. In **Set Up Scan**, drop a folder or choose individual MKVs from one folder. Use the checkboxes to exclude extras. **Include subfolders** controls which videos appear.
3. Enter the series title and optional year, click **Find**, choose the series and set the season. For cached series, enter `tmdb:123` with the actual ID. Keep the current folders to rename in place. The menu beside **Scan Season** offers **Test Folder Access**, which creates and removes a temporary file and hard link.
4. Open **Options** to import local subtitles, choose up to three reference versions per episode or adjust speech recognition. Choose **Local only** to avoid subtitle downloads. Each online reference may consume quota.
5. Click **Scan Season** or queue multiple seasons. Scans never rename videos. **Scan History** reopens results. Your choices stay with each scan during the session. Older scans open read-only and offer **Set Up Rescan**.
6. In **Review Matches**, select **To Review** to focus on uncertain files. Compare the suggested episode, competing matches and dialogue. Click **Play at** to preview the matching section. Drag the time slider to generate a new 45-second preview, or choose **Open Original** for full playback.
7. Choose an episode and click **Verify & Include** only after checking it, or choose **Skip File**. Unresolved videos stay excluded. Resolve any duplicate assignments. Use **Naming** for Plex or Jellyfin filenames and optional sidecars. **Preview Renames** shows the exact paths before confirmation.

### Keyboard shortcuts

| Action | Shortcut |
| --- | --- |
| Show or hide the sidebar | ⌃⌘S |
| New scan | ⌘N |
| Open a folder or individual videos | ⌘O or ⇧⌘O |
| Scan season | ⌘R |
| Pause or resume | ⌘P |
| Next file to review | ⌘] |
| Preview renames | ⌘Return |
| Open scan history | ⌘Y |

For example, a confirmed match for `D1_t03.mkv` might become `Example Series (2020) - S01E02 - The Crossing.mkv`.

## Naming and recovery

- The filename pattern supports `{show}`, `{code}` and `{title}`. Keep the episode code. DVD order is optional. For a three-episode disc with broadcast episode 2 first, use `2,1,3`. Matching remains based on dialogue. The order affects output numbering only.
- Sidecar handling is opt-in. Matching filenames such as `D1_t03.en.srt` retain their language suffix. Review every proposed path before confirming. Files stay on the same volume, which must support hard links.
- **Scan History → Preview Undo** reverses completed moves after checking fingerprints and collisions. Partial operations require journal inspection and a fresh scan. The app never overwrites a destination.
- Intro and credit filtering uses timing. Extra audio windows help distinguish ambiguous matches. Possible bonus or combined files are flagged heuristically. Verify these manually. The app does not split videos.

## Queue and automation

Use **Add to Queue** for each season, then **Run Queue**. Pause and resume an active scan. After interruption, resume the saved queue to reuse completed file results when the files, settings and references still match. A rename is never replayed automatically.

Select all videos in a folder and choose **Watch This Folder** from the menu beside **Scan Season**. Each entry in **Watched Folders** monitors one configured season while the app is running. It includes existing files and checks for stable size and modification time every 30 seconds when idle. An unchanged file can still be an unfinished rip. Wait for MakeMKV to finish and inspect the results. Watched scans can use API quota. They never rename automatically. Remove a watch to stop monitoring.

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
