# Episode Matcher

[**Download for Mac**](https://github.com/walt11/EpisodeMatcher/releases/latest) · Apple Silicon · macOS 26 or later

Episode Matcher identifies TV episodes ripped with MakeMKV by comparing dialogue against episode subtitles. Review the proposed Plex filenames and approve exactly which videos to rename. The app can rename files in place or organize them under a TV folder. Cross-volume moves require explicit approval in Naming.

## Install

1. Download the **.dmg** from [GitHub Releases](https://github.com/walt11/EpisodeMatcher/releases/latest).
2. Open it and drag **Episode Matcher** to **Applications**. Quit an older copy before replacing it.
3. Launch the installed app. Python, FFmpeg and the local speech engine are included.

**Upgrading from 2.0.x?** Install 2.1.0 or later manually once. Future releases appear under **Episode Matcher → Check for Updates…**. Automatic checks run daily while the app is open. Toggle them in the same menu. Sparkle checks signed release information from GitHub and verifies the download. You choose when to install.

## Match a season

1. Open **Settings**. For TMDB or guide comparisons, enter a [TMDB](https://www.themoviedb.org/settings/api) read token or API key. For online reference downloads, add your [OpenSubtitles](https://www.opensubtitles.com/) API key and login. Leave the account fields empty to reuse an existing saved login. **Check Keychain** tests access with a temporary item.
2. In **Set Up Scan**, drop a folder or choose individual MKVs from one folder. Use the checkboxes to exclude extras. **Include subfolders** controls which videos appear.
3. Enter the series title and optional year, click **Find**, choose the series and set the season. For cached series, enter `tmdb:123` with the actual ID. Keep the current folders to rename in place. The menu beside **Scan Season** offers **Test Folder Access**, which tests renaming with disposable files.
4. Open **Options** to import local subtitles, choose up to three reference versions per episode or adjust speech recognition. Choose **Local only** to avoid subtitle downloads. Each online reference may consume quota.
5. Click **Scan Season** or queue multiple seasons. Scans never rename videos. Use **Scan History → Reload Matches** to reopen a saved scan for editing.
6. In **Review Matches**, select **To Review** to focus on uncertain files. Compare the suggested episode, competing matches and dialogue. Click **Play at** to preview the matching section. Drag the time slider to generate a new 45-second preview, or choose **Open Original** for full playback.
7. Choose an episode and click **Verify & Include** only after checking it, or choose **Skip File**. Unresolved videos stay excluded. Resolve any duplicate assignments. Use **Naming** for Plex or Jellyfin filenames and optional sidecars. **Preview Renames** shows the exact paths before confirmation.

Review Matches sorts by assigned episode number, falling back to the top suggestion. Files without an episode appear last. **Next File to Review** follows this order. The Videos list recognizes season and episode codes in filenames. **Closest matches** stays ranked by confidence.

### Reapply saved matches

In **Scan History**, choose **Reload Matches** beside the season. The app checks the saved file fingerprints at their original paths and follows recorded renames and undos. It reuses the existing dialogue analysis without transcribing audio or downloading subtitles. Reconnect network storage before reloading. **Show Excluded** lists missing, changed or ambiguous videos. A file moved manually outside the recorded paths needs to be restored or rescanned.

Review the assignments, adjust **Naming** if needed, then choose **Preview Renames**. Files already at the requested destination are omitted. Check **Recovery** for interrupted batches, especially if a video moved but its subtitle did not. No files change until you confirm. New reviews retain assignments, skips, manual verifications and naming settings after applying. Older scans without a saved draft use the original suggestions. Check those before proceeding. The history row’s menu still offers **View Original Results** and **Set Up Rescan**.

### Distinguish split and combined episodes

In **Set Up Scan**, choose a series and season to open **Episode Guide**. You can do this without adding videos. Filter by episode code, air date, title or words from a synopsis. The guide shows the provider’s numbering, air dates, runtimes, summaries and available TMDB stills. Related titles such as \`London (1)\` and \`London (2)\` are marked together. Switch back to **Videos** to check your file selection.

With either series source, choose **Compare OpenSubtitles** beside an episode. The app searches the top English listings by episode number, related numbers and shared title using your OpenSubtitles application key. The comparison shows the provider's episode number, release name, filename and file ID. Filter by part label to separate individual parts, possible combined releases and ambiguous results. Viewing listings does not request download links or select files for scanning. Click **Use for S06E01** (or the displayed episode code) to select a specific file for that episode. The scan downloads it if needed, verifies the series and season, and uses it exclusively for that episode. Click **Clear** to return to automatic matching. **Local only** pauses these choices.

Choose **Compare Guides** to check TMDB against TVmaze. Unique titles are paired first, then remaining numbers. **Differences only** highlights shifted numbering, missing entries, title changes, air dates and possible combined cuts. Your selected provider controls numbering. Review Matches flags long videos, multiple episode codes and distinct dialogue matches in each half for manual review.

An unqualified title such as \`London\` is ambiguous. A name containing \`S06E01E02\` suggests a combined episode. Check the file against the synopsis and dialogue before including it. For cached subtitles, **Last cue** shows the latest timed subtitle ending, which can help distinguish a single part from a combined broadcast. Neither the cue time nor the provider's runtime proves the cut. The app does not split video files or change episode numbers based on these hints.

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
- Sidecar handling is opt-in. Matching filenames such as `D1_t03.en.srt` retain their language suffix. Review every proposed path before confirming.
- **Scan History → Preview Undo** reverses completed moves after checking fingerprints and collisions. For an interrupted rename or undo, open **Scan History → Recovery**. Inspect the journal, then preview rollback of verified moves. If both names exist or neither copy can be verified, the app leaves them alone. Dismissing the reminder keeps the journal. The preview rejects existing destinations.
- Intro and credit filtering uses timing. Extra audio windows help distinguish ambiguous matches. Possible bonus or combined files are flagged heuristically. Verify these manually. The app does not split videos.

### Network shares

Connect in Finder through **Network** and keep both paths on the same mounted share. Leave **Rename location** blank to rename files in their current folder. **Test Folder Access** beside Scan Season tries a disposable rename and undo. In the preview, look for **Rename in place · No media copies**. Same-volume operations never fall back to copying the video, even with a saved Verified transfer setting. If the share refuses the rename, the batch stops.

The app tries exclusive rename, then a hard link when supported. On shares without either, it creates a tiny unique reservation at the destination with exclusive creation, verifies the reservation and replaces it with the original using a filesystem rename. Only small samples of the video are read. The reservation check and rename are separate operations. Pause other apps or users that could replace files in the folder during this window. A disconnect can leave a reservation behind. Inspect both names and **Scan History → Recovery** before retrying. Keep backups.

### Verified transfer

For a different destination volume, enable **Naming → Verified transfer**. This stages each file on the destination, flushes it and compares the complete SHA-256 hashes of both copies. It publishes without overwriting an existing file and checks identity again before removing the source. Undo also requires both volumes and sufficient space. Keep backups. A batch is a series of individual moves and can stop partway through. Two separate shares on one NAS can appear as different volumes. New scan fingerprints sample the beginning, middle and end of a file along with its size, modification time, inode and device. Changes outside the samples can escape detection if all metadata also matches.

### Season review and metadata

**Overview** shows recent scans, active progress, current review counts, the last reported quota, available disk space and watched folder status. Use **Season Grid** in Review Matches to see assignments. Click an episode with a file selected or drag a row onto a card. Confirm the assignment after checking the evidence. Command-click or Shift-click to select multiple rows and use the context menu to include high-confidence files or skip selections. Space requests Quick Look where macOS supports the file format. Drag the divider to resize the review panes.

Chapter and filename hints can flag contradictory matches. Competing files receive suggestions based on available episodes and dialogue scores. These suggestions and the Probable label are heuristics for review. Only high-confidence rows start included. Videos with identical samples and size are checked by full content hash before reusing a result. To number episodes continuously across seasons, enter the previous episode count with a plus sign in Naming, such as \`+24\` to start at 025.

Choose TVmaze in Set Up Scan to search without a TMDB key. TVmaze automatically disables legacy imports and keeps your subtitle preference. OpenSubtitles uses the linked IMDb series ID. If the link is missing, choose TMDB or supply local SRT, VTT or TXT files in Options. Comparing both providers requires a TMDB key and an IMDb link. Episode data provided by [TVmaze](https://www.tvmaze.com/api) is available under [CC BY-SA](https://creativecommons.org/licenses/by-sa/4.0/).

## Queue and automation

Use **Add to Queue** for each season, then **Run Queue**. Pause and resume an active scan. After interruption, resume the saved queue to reuse completed file results when the files, settings and references still match. A rename is never replayed automatically.

Select all videos in a folder and choose **Watch This Folder** from the menu beside **Scan Season**. Each entry in **Watched Folders** monitors one configured season while the app is running. It includes existing files and checks for stable size and modification time every 30 seconds when idle. An unchanged file can still be an unfinished rip. Wait for MakeMKV to finish and inspect the results. Watched scans can use API quota. They never rename automatically. Remove a watch to stop monitoring.

**Settings → Speech & Data** lists cached models after Refresh and can download the selected model ahead of time. Overview shows the last remaining quota reported by OpenSubtitles with its timestamp. Enable completion notifications or choose a color scheme in **General**.

**Settings → Automation** controls speech CPU threads, processor preference, concurrent media probes, a daily start hour, battery pauses, idle sleep prevention, menu bar status and the Scan Season shortcut. Keep the app running during the scheduled hour. The queue runs once per day during that hour. Independent jobs continue after a failure. Unavailable folders retry every minute, and selected temporary connection failures retry twice. Use Run Queue to retry other jobs. Use **Change → Save Folder** for frequently used locations. Mount network shares in Finder.

Watch mode waits for stable size and timestamps for 120 seconds by default. It also waits for the MakeMKV desktop app to close unless you disable that preference. This uses file observations and running applications. There is no direct control of MakeMKV. An interrupted writer can look idle. Files are recorded as processed after successful inspection.

### Optional media server

In **Settings → Library**, choose Plex or Jellyfin. Supply a trusted HTTPS server URL and token, plus the TV library number for Plex or an optional parent ID for Jellyfin. Test the connection to save a token in Keychain. The two automatic actions default to off. Preview checks compare series title, broadcast season and episode numbers. Identically titled remakes, unmatched names or different ordering can produce misleading results. Check these manually. The refresh option requests a Plex section refresh or a Jellyfin library refresh after changes.

## Privacy and storage

- Videos and speech recognition stay on your Mac. Searches go to your selected provider. TMDB artwork requests go to TMDB image hosting. Online reference lookups contact OpenSubtitles and may use your download allowance. Use only references you have permission to access.
- The first audio scan downloads the selected Whisper model from Hugging Face. Auto mode tries Apple Metal and falls back to CPU. Embedded text subtitles are preferred. Image subtitles need audio matching.
- Saved credentials use macOS Keychain. Update checks contact GitHub. Turning off automatic checks leaves manual checks available.
- Finder → Go → Go to Folder opens `~/Library/Application Support/Episode Matcher/work/automatic/`. Season metadata, references, plans and journals persist across upgrades. Keep plans and journals private because they contain local paths and short dialogue excerpts. Queue and watch settings persist in user defaults.
- Enable the import option to reuse missing metadata and references from `~/Desktop/episode-matcher`. For another cache, copy only the corresponding `season.json` and authorized `refs-en` files into `tmdb-<id>/season-<nn>/` under that folder. Preserve newer files. Local subtitle references need an episode code such as `S01E02.srt`.

This product uses the TMDB API but is not endorsed or certified by TMDB.

**Overview → Export Diagnostics** writes a JSON file locally with app version, operating system, hardware capacity and operation counts. It omits free-form logs, filenames, credentials, server addresses and dialogue. Review the file before sharing.

## Development

See [Building and publishing](RELEASING.md) for the native ARM64 build, automated tests, Apple notarization and signed Sparkle update workflow. The desktop app uses SwiftUI, AVKit, a Python worker, an Objective-C Sparkle bridge, FFmpeg and faster-whisper. The matching engine and saved plan format remain at 1.3.0.

The installer includes third-party notices and FFmpeg source. The earlier 2.x interface used Tcl/Tk.
