<h1 align="center">shira</h1>
<p align="center"><img src="logo.svg" height="200" alt="shira logo" /></p>
<h4 align="center">A smart music downloader</h4>
<p align="center">
  <em>Download music from YouTube, YouTube Music, and SoundCloud with rich metadata and minimal effort.</em><br />
  <em>Fork maintained at <a href="https://github.com/Warsaw-Pact/shira">Warsaw-Pact/shira</a>.</em>
</p>

## What's Fixed in This Fork

- Removed the pinned `yt-dlp==2026.6.9` constraint in `pyproject.toml` and `requirements.txt` and switched to `yt-dlp[default]` for JavaScript challenge solving.
- Unpinned `ytmusicapi==1.12.1` in `pyproject.toml` and `requirements.txt` and updated it to `ytmusicapi>=1.12.5`.
  - Note: `uv.lock` still needs to be refreshed locally with `uv lock --upgrade-package yt-dlp --upgrade-package ytmusicapi` (then committed) before `uv sync` / `uv run` picks up the new constraints.
- Passed `js_runtimes: {"node": {}}` to `yt_dlp.YoutubeDL` in [`shiradl/dl.py`](./shiradl/dl.py) so YouTube signature/n-challenges are solved properly.
- Fixed the `--itag` option so the default `auto` tries `"141/140/bestaudio[ext=m4a]/bestaudio"` (prioritizing 256kbps AAC Premium when cookies are provided), while still honoring explicit itags/formats.
- Restored SoundCloud downloads by replacing the unsupported `"audio_preference"` `yt-dlp` option with `"format": "mp3"` in [`shiradl/dl.py`](./shiradl/dl.py).
- Fixed `UnboundLocalError` for `temp_location` and replaced the broken `-f`/`-t` warning block in [`shiradl/cli.py`](./shiradl/cli.py) with a pre-download resolved-path check using `click.confirm`.
- Fixed the `--audio-preference` `click.Choice` definition in [`shiradl/cli.py`](./shiradl/cli.py) (separate format choices instead of one comma-separated string).
- Fixed Python 3.11 f-string syntax compatibility and prevented `mbtag` from wiping existing `mb_*` tags on fetch failures or empty matches in [`shiradl/mbtag.py`](./shiradl/mbtag.py).
- Fixed multi-URL state leakage (`soundcloud` / `final_path`), lyrics fetching on track 1, `ffprobe` path resolution, `https://` download URL scheme, MP3 `faststart` handling, `save_cover` ignoring `cover_bytes`, `smart_tag`/`get_year`/`dash_split`/`clean_title` edge cases, portrait/RGBA cover handling, MusicBrainz `joinphrase`/Lucene/state-leakage bugs, and exit codes / config validation / duplicate tracebacks in `cli.py`.
- Added automatic retry with `Retry-After` and incremental backoff for MusicBrainz HTTP 503 errors in [`shiradl/musicbrainz.py`](./shiradl/musicbrainz.py).
- Added `genre`, `composer`, and `copyright` tagging (formatted for Windows Media Player Legacy, with `--exclude-tags` support and no invented values), a separate non-critical error counter in the final `Done (...)` summary, and an interactive prompt to retry failed MusicBrainz tag fetches directly on already-downloaded files.
- Added an offline unit test suite in [`tests/unit.test.py`](./tests/unit.test.py).

## Installation (Quick Start)

### Step 1 — System requirements

Install [Python](https://www.python.org/downloads/) (**3.11+**), `ffmpeg` (with `ffprobe`, see [Installing ffmpeg](#installing-ffmpeg) or [specify it with `--ffmpeg-location`](#configuration)), and **`nodejs`** (required by `yt-dlp` to solve YouTube's JavaScript challenges; also available at [nodejs.org](https://nodejs.org/)):

- **Fedora:**
  ```bash
  sudo dnf install -y ffmpeg nodejs
  ```
- **Debian/Ubuntu:**
  ```bash
  sudo apt install -y ffmpeg nodejs
  ```
- **Windows ([scoop](https://scoop.sh)):**
  ```powershell
  scoop install main/ffmpeg main/nodejs
  ```

Verify all three tools are available in your `PATH`:

```bash
python3 --version && ffmpeg -version && node --version
```

### Step 2 — Install

Choose one method (installs this fork from GitHub):

1. **uv** (recommended) — [install uv](https://docs.astral.sh/uv/getting-started/installation/), then run:
   ```bash
   uv tool install git+https://github.com/Warsaw-Pact/shira
   ```
2. **pipx** — [install pipx](https://pipx.pypa.io/stable/installation/#installing-pipx), then run:
   ```bash
   pipx install git+https://github.com/Warsaw-Pact/shira
   ```
3. **Local `.venv` (`pip`):**
   ```bash
   git clone https://github.com/Warsaw-Pact/shira
   cd shira
   python3 -m venv .venv
   # Linux/macOS:
   source .venv/bin/activate
   # Windows (Command Prompt / PowerShell):
   # .venv\Scripts\activate
   pip install -e .
   ```
4. **Local installation with `uv` (for development):** see [Contributing](#contributing).

> To run shira once without installing:
> ```bash
> uvx --from git+https://github.com/Warsaw-Pact/shira shiradl <args>
> ```

### Step 3 — Verify

Confirm the CLI works, then run a quick test download (keep the URL in quotes):

```bash
shiradl --help
shiradl "https://music.youtube.com/watch?v=HdX2COsY2Xk"
```

### Updating

If you have previously installed this fork, update it to the latest version if downloads stop working:

- [uv](https://docs.astral.sh/uv/getting-started/installation/): `uv tool install --force git+https://github.com/Warsaw-Pact/shira`
- [pipx](https://pipx.pypa.io/stable/installation/#installing-pipx): `pipx install --force git+https://github.com/Warsaw-Pact/shira`
- **Local `.venv`:** make sure you are inside the `shira` folder with `.venv` activated (`source .venv/bin/activate` on Linux/macOS or `.venv\Scripts\activate` on Windows), then run:
  ```bash
  git pull && pip install -e . && pip install -U "yt-dlp[default]"
  ```

**Guides**: [Using a cookies file](#setting-a-cookies-file), [**Troubleshooting**](#troubleshooting)

## Usage Examples

- `shiradl https://music.youtube.com/watch?v=HdX2COsY2Xk` **YouTube Music**
- `shiradl https://www.youtube.com/watch?v=X0-AvRA7kB0` **YouTube (video)**
- `shiradl https://soundcloud.com/neffexmusic/fight-back` **SoundCloud**
- `shiradl https://music.youtube.com/playlist?list=PLC1og_v3eb4jE0bmdkWtizrSQ4zt86-3D` **Album/Playlist**
- `shiradl -u ./links.txt` **List of links to download**
  - Note: extra query parameters after `&` (such as `&list=...` on a `watch?v=...` URL) are stripped so only the single track is downloaded; use a `playlist?list=...` URL to download an entire playlist.
  - [See all CLI options/flags](#configuration)

For adding MusicBrainz IDs to existing audio files, see the work-in-progress `mbtag` utility in [`mbtag.md`](./mbtag.md).

## Goals

- Provide an easy way to download audio from YouTube Music, YouTube, or SoundCloud
  - Instead of a GUI or manual prompts like [tiger](https://github.com/KraXen72/tiger), shira runs non-interactively once started (aside from the `-f`/`-t` safety confirmation).
- Provide objectively correct or reasonable music metadata and properly tag music files.
  - Objectively correct: shira queries the [MusicBrainz Database](https://musicbrainz.org) and [YouTube Music's API](https://github.com/sigma67/ytmusicapi).
  - Reasonable fallback: for regular YouTube videos, tags are inferred from `title`, `channel`, `upload_date`, etc.

## Tagging

- Adds a [variety of metadata](#tag-variables) to music files in [native tags](https://github.com/OxygenCobalt/Auxio/wiki/Supported-Metadata) (`m4a`, `mp3`).
- Embeds proper `m4a` (iTunes) and `mp3` (ID3v2.4) tags with [mediafile](https://github.com/beetbox/mediafile).
- Uses [YouTube Music's API](https://github.com/sigma67/ytmusicapi) to get album/track info.
- Uses the [MusicBrainz API](https://musicbrainz.org/doc/MusicBrainz_API) to resolve MusicBrainz IDs:
  - `track`, `album`, `artist`, and `albumartist` IDs
  - Falls back to `artist` and `albumartist` if the recording isn't found, but the artist is.
- Uses the smart-metadata system from [tiger](https://github.com/KraXen72/tiger) for non-music videos (collects candidate values for each tag and picks the most common).
- Cleans up messy titles into more reasonable ones:
  - `IDOL【ENGLISH EDM COVER】「アイドル」 by ARTIST【Artist1 x @Artist2 】` => `IDOL [ENGLISH EDM COVER] [アイドル] by ARTIST`
- Turns non-square video thumbnails into 1:1 album covers (see [Smart crop](#smart-crop)).

## About & Credits

- **This software is for educational purposes only and comes without any warranty**; see [LICENSE](./LICENSE).
- Credits for copyright-free example tracks used: [Andy Leech](https://soundcloud.com/andyleechmusic), [4lienetic](https://soundcloud.com/4lienetic), [NEFFEX](https://soundcloud.com/neffexmusic).
- The name **Shira** was inspired by the saber-toothed [tiger](https://github.com/KraXen72/tiger) from [Ice Age](https://iceage.fandom.com/wiki/Shira).
- It also means ['poetry', 'singing', or 'music'](https://www.wikiwand.com/en/Shira_\(given_name\)) in Hebrew.
- Based on [tiger](https://github.com/KraXen72/tiger) and [Glomatico's YouTube Music Downloader](https://github.com/glomatico/gytmdl).
- Project logo is based on this [DeviantArt fanart](https://www.deviantart.com/f-a-e-l-e-s/art/Ice-age-5-Shira-and-Diego-757174602), modified, vectorized, and cleaned up.
- Thanks to [this pydantic blogpost](https://pydantic.dev/articles/inline-snapshot) for introducing `inline-snapshot` for testing.
- Thanks to KraXen72 for creating [shira](https://github.com/KraXen72/shira).

### Support development

This fork does not accept donations. If you'd like to support the original project, visit [KraXen72/shira](https://github.com/KraXen72/shira).

## Configuration

Shira can be configured using command line arguments or a config file.

The config file is created automatically on first run at `~/.shiradl/config.json` on Linux/macOS and `%USERPROFILE%\.shiradl\config.json` on Windows. Command line arguments override config file values.

| Command line argument / Config file key | Description | Default value |
| --- | --- | --- |
| `-f`, `--final-path` / `final_path` | Path where downloaded files are saved. | `./YouTube Music` |
| `-t`, `--temp-path` / `temp_path` | Path where temporary files are saved. | `./temp` |
| `-c`, `--cookies-location` / `cookies_location` | Location of the cookies file. | `null` |
| `--ffmpeg-location` / `ffmpeg_location` | Location of the FFmpeg binary (`ffprobe` is looked up beside it or on `PATH`). | `ffmpeg` |
| `--config-location` / `-` | Location of the config file. | `<home folder>/.shiradl/config.json` |
| `-i`, `--itag` / `itag` | Itag or `yt-dlp` format selector (`auto` tries `141/140/bestaudio[ext=m4a]/bestaudio`). [More info](#itags) | `auto` |
| `--cover-size` / `cover_size` | Size of the cover (`0 <= size <= 16383`). | `1200` |
| `--cover-format` / `cover_format` | Format of the cover (`jpg` or `png`). | `jpg` |
| `--cover-quality` / `cover_quality` | JPEG quality of the cover (`1 <= quality <= 100`). | `94` |
| `--cover-img` / `cover_img` | Path to an image or folder of images. [More info](#cover-img) | `null` |
| `--cover-crop` / `cover_crop` | `auto`, `crop`, or `pad`. [More info](#smart-crop) | `auto` |
| `--audio-preference` / `audio_preference` | Preferred audio format (`opus`, `aac`, `mp3`, `m4a`, `ogg`). Placeholder; not yet applied during download. | `mp3` |
| `--template-folder` / `template_folder` | Template for album folders as a format string. | `{albumartist}/{album}` |
| `--template-file` / `template_file` | Template for track files as a format string. | `{track:02d} {title}` |
| `-e`, `--exclude-tags` / `exclude_tags` | Comma-separated tags (no spaces) to exclude from tagging. | `null` |
| `--truncate` / `truncate` | Maximum length of file/folder names (values `<= 4` disable truncation). | `60` |
| `-l`, `--log-level` / `log_level` | Log level (`DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`). | `INFO` |
| `-s`, `--save-cover` / `save_cover` | Save cover as a separate file. | `false` |
| `-o`, `--overwrite` / `overwrite` | Overwrite existing files. | `false` |
| `-p`, `--print-exceptions` / `print_exceptions` | Print tracebacks when errors occur. | `false` |
| `-u`, `--url-txt` / `-` | Treat positional URLs as paths to text files containing URLs. | `false` |
| `-n`, `--no-config-file` / `-` | Don't read or create the config file. | `false` |
| `-w`, `--single-folder` / `single_folder` | Wrap singles in their own folder instead of placing them directly inside the artist folder. | `false` |
| `--use-playlist-name` / `use_playlist_name` | Append the playlist name to the final location when downloading a playlist. | `false` |
| `--no-download` / `-` | Skip actual download; write a silent stub file for metadata-only testing. | `false` |

### Itags

The default `itag` value is `auto`, which passes `141/140/bestaudio[ext=m4a]/bestaudio` to `yt-dlp`. Pass a specific itag/format (e.g., `-i 140`) to override it:

- `140` (128kbps AAC) — standard free-account audio format.
- `141` (256kbps AAC) — available for YouTube Premium accounts alongside `--cookies-location`.
- `251` (128kbps Opus) — often unavailable on some tracks; prefer `auto` or `140`.

SoundCloud downloads use MP3 (`"format": "mp3"`).

- SoundCloud also offers Opus, which is currently not used due to past [reports of lower quality](https://www.factmag.com/2018/01/04/soundcloud-mp3-opus-format-sound-quality-change-64-128-kbps/) (though [those claims are debated](https://old.reddit.com/r/Techno/comments/bzodax/soundcloud_compression_128kbps_mp3_vs_64_kbps/)).

### Tag variables

The following variables can be used in `--template-folder` / `--template-file` and/or `--exclude-tags`:

- `title`, `album`, `artist`, `albumartist`, `track`, `tracktotal`, `year`, `date`, `genre`, `composer`, `copyright`, `comments`, `lyrics`, `mb_releasetrackid`, `mb_releasegroupid`, `mb_artistid`, `mb_albumartistid`
- `genre`, `composer`, and `copyright` are formatted for compatibility with Windows Media Player Legacy (`; `-separated when multiple values exist). `genre` and `composer` are populated from MusicBrainz recording details (`inc=genres+tags+artist-rels+work-rels+work-level-rels`); `copyright` is written only when real copyright metadata is present in `yt-dlp` or MusicBrainz (never invented). Empty values are left unset.
- `cover` can be passed to `--exclude-tags` to skip embedding cover art (it is not a filename template variable).
- To exclude all MusicBrainz ID tags, add `mb*` to `exclude_tags`. (Passing `genres` also excludes `genre`.)
- `disc` and `disctotal` are always written as `1`.

### Cover formats

Can be either `jpg` or `png`.

### Cover img

- Pass a path to an image file to use it for all downloaded tracks.
- Pass a path to a folder and shira will use the first `.jpg`, `.jpeg`, or `.png` whose stem matches the track/video ID.
  - You don't need covers for every track in a playlist/album.
  - SoundCloud also matches the image stem against the URL slug, e.g.:
    `https://soundcloud.com/yatashi-gang-63564467/lovely-bastards-yatashigang` => `lovely-bastards-yatashigang.jpg` / `.png`

### Smart crop

For non-square thumbnails (e.g., 16:9 YouTube videos or portrait artwork), `--cover-crop` controls how the 1:1 cover is generated:

- `auto` (default): samples pixels near the four corners; crops to a centered square if the corners are uniform, otherwise pads to a square using the corner or dominant color.
- `crop`: always crops a centered 1:1 square.
- `pad`: always pads the shorter dimension to make a 1:1 square.

## Troubleshooting

- **`shiradl: command not found`:**
  - If you installed with a local `.venv`, make sure the virtual environment is activated (`source .venv/bin/activate` on Linux/macOS or `.venv\Scripts\activate` on Windows) and that you ran `pip install -e .` from inside the `shira` folder.
- **`couldn't fetch tags from musicbrainz` (`status code 503`):**
  - The MusicBrainz server is temporarily busy. Shira automatically retries with `Retry-After` and backoff, and still saves the track using basic tags if all retries fail.
- **`Requested format is not available` / `Signature solving failed` / `n challenge solving failed`:**
  - Make sure `nodejs` is installed and available in your `PATH`.
  - Update `yt-dlp` inside your environment (`pip install -U "yt-dlp[default]"`).
- If shira still can't download songs, try [updating](#updating):
  - uv: `uv tool install --force git+https://github.com/Warsaw-Pact/shira`
  - pipx: `pipx install --force git+https://github.com/Warsaw-Pact/shira`
  - uvx: `uvx --from git+https://github.com/Warsaw-Pact/shira shiradl <args>`
- `python: No module named shiradl`:
  - Make sure you are not inside the inner `shiradl/` package directory (e.g., `shira/shiradl`). Move up one directory (`cd ..`) and retry.
- **Python version:** Python **3.11+** is required (`match`/`case`, `X | Y` unions, and `typing.NotRequired` are used throughout).

### Uninstalling

If you're uninstalling because shira doesn't work, consider opening a pull request on [Warsaw-Pact/shira](https://github.com/Warsaw-Pact/shira/pulls) (GitHub Issues are currently disabled on this fork).

- **uv:** `uv tool uninstall shiradl`
- **pipx:** `pipx uninstall shiradl`

### Installing ffmpeg

#### Installing ffmpeg with scoop (Windows)

- Install [scoop](https://scoop.sh) by running the PowerShell command on their website.
- Run `scoop install main/ffmpeg`.
- Scoop adds `ffmpeg` (and `ffprobe`) to `PATH`. Update with `scoop update ffmpeg`.

#### Installing ffmpeg on Windows (manual install)

- Related: [Comprehensive tutorial with screenshots](https://phoenixnap.com/kb/ffmpeg-windows)
- Download a zip build of ffmpeg: [gyan.dev](https://www.gyan.dev/ffmpeg/builds/) / [BtbN mirror](https://github.com/BtbN/FFmpeg-Builds/releases).
- Extract it somewhere without spaces, e.g., `C:\ffmpeg`.

##### Adding ffmpeg to PATH

- Open **Edit the system environment variables** from the Start Menu.
- Select `Path` under User variables and click **Edit**.
- Click **New** and add `C:\ffmpeg\bin` (the folder containing `ffmpeg.exe`).
- Click **OK**. Verify with `ffmpeg -version` and `ffprobe -version`.

#### Pointing to ffmpeg manually

- Use `ffmpeg_location` in the [config](#configuration) or `--ffmpeg-location` on the CLI to point to the `ffmpeg` / `ffmpeg.exe` binary.
- Keep `ffprobe` (`ffprobe.exe` on Windows) in the same directory or on `PATH`.

#### Installing ffmpeg on Linux

- Use your distro's package manager to install `ffmpeg` (for example: `sudo apt install -y ffmpeg` on Debian/Ubuntu, `sudo dnf install -y ffmpeg` on Fedora, or `sudo pacman -S ffmpeg` on Arch).

### Setting a cookies file

- With a cookies file, you can download age-restricted tracks, private playlists, and 256kbps AAC audio (itag `141`) if you have YouTube Premium.
- Export cookies on `https://music.youtube.com` using the [Chrome extension](https://chrome.google.com/webstore/detail/gdocmgbfkjnnpapoeobnolbbkoibbcif) or [Firefox extension](https://addons.mozilla.org/en-US/firefox/addon/cookies-txt/).

## Contributing

- Pull requests are welcome! (GitHub Issues are currently disabled on this fork.)
- Prerequisites: `ffmpeg`, `nodejs`, and [uv](https://docs.astral.sh/uv/getting-started/installation/).
- Install Python 3.11 (matches `.python-version`):
  - [mise](https://mise.jdx.dev): `mise install`
  - [uv](https://docs.astral.sh/uv/concepts/python-versions/): `uv python install 3.11` (or `uv sync`)
- Fork this repo, install dependencies with `uv sync`, test with `uv run shiradl <url>`, and open a pull request.
- If you're planning a large change, mention the motivation clearly in your pull request description.

### Running tests

- **Install dev dependencies:** `uv sync` (includes dev deps automatically)
- Run offline unit tests: `uv run task test:unit`
- Run all tests: `uv run task test` (includes live downloads and takes a couple of minutes)
- Other test suites:
  - **Smoke** (`uv run task test:smoke`): downloads 3 songs and checks file size & metadata.
  - **Metadata** (`uv run task test:meta`): skips downloading (`--no-download`) and checks metadata snapshots.
  - **Download** (`uv run task test:dl`): performs real downloads and verifies file sizes.
- To review/refresh inline snapshots: `uv run pytest tests/metadata.test.py -v --inline-snapshot=review`
- Append extra `pytest` args after `--` when using `uv run task`.

### Publishing a new release

Note: `.github/workflows/publish.yml` is inherited from upstream and publishes via PyPI trusted publishing (`environment: pypi`) for the package name `shiradl`. For this fork, users normally install directly from GitHub unless PyPI publishing is reconfigured for a separate package name.

1. Bump the version: `uv version --bump patch` (or `minor` / `major`).
2. Commit the bump: `git commit -am "chore: bump version to X.Y.Z"`.
3. Tag and push: `uv run task release` (runs `./scripts/release.sh`, which creates `vX.Y.Z` and pushes commits and tags).
