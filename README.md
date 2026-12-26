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
2. Enter a series title, optional year and season. Choose the folder of MKV files for that season. Leave the Plex destination blank to rename in place.
3. Choose **Scan episodes**. Confirm the series if asked. Scanning never renames files.
4. Compare the suggestions, scores and alternatives. Scores measure similarity. Runtime alone cannot trigger a high-confidence match. Open a video to verify uncertain choices before approving them.
5. Select **Rename selected…** and review every source and destination before confirming.

For example, a confirmed match for `D1_t03.mkv` might become `Example Series (2020) - S01E02 - The Crossing.mkv`.

Existing filenames are protected. Moving between volumes and filesystems without hard links is unsupported. Sidecars stay in place. Review multi-episode files and extras manually. After an interrupted rename, inspect the journal and rescan before retrying.

## Privacy and storage

- Videos and speech recognition stay on your Mac. Series searches contact TMDB. Online reference lookups contact OpenSubtitles and may use your download allowance. Use only references you have permission to access.
- The first audio scan downloads the selected Whisper model from Hugging Face. Auto mode tries Apple Metal and falls back to CPU. Embedded text subtitles are preferred. Image subtitles need audio matching.
- Saved credentials use macOS Keychain. Update checks contact GitHub. Turning off automatic checks leaves manual checks available.
- Finder → Go → Go to Folder opens `~/Library/Application Support/Episode Matcher/work/automatic/`. Season metadata, references, plans and journals persist across upgrades. Keep plans and journals private because they contain local paths.
- To reuse a previous cache, launch once and copy only the corresponding `season.json` and authorized `refs-en` files into `tmdb-<id>/season-<nn>/` under that folder. Preserve newer files. Local subtitle references need an episode code such as `S01E02.srt`.

This product uses the TMDB API but is not endorsed or certified by TMDB.

## Development

See [Building and publishing](RELEASING.md) for the native ARM64 build, automated tests, Apple notarization and signed Sparkle update workflow. The desktop app uses Python/Tk Aqua, an Objective-C Sparkle bridge, FFmpeg and faster-whisper. The matching engine and saved plan format remain at 1.3.0.

The installer includes third-party notices and FFmpeg source. See also the [Tcl/Tk terms](Tcl-Tk.txt).
