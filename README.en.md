# xdl — X (Twitter) Media Downloader and Gallery

[![CI](https://github.com/CandyACE/x-downloader/actions/workflows/ci.yml/badge.svg)](https://github.com/CandyACE/x-downloader/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![Version 0.4.0](https://img.shields.io/badge/version-0.4.0-green.svg)](CHANGELOG.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

> Authenticate to X with browser cookies, download images, GIFs, and videos,
> and keep media, tweet metadata, thumbnails, download state, and search data
> together in a SQLite gallery database.
>
> **No X Developer Account or API key is required.**

[中文](README.zh-CN.md) | English

![xdl CLI](docs/screenshot.svg)

## Important: folder download mode has been removed

The current version uses **SQLite single-file storage only**:

- `xdl user`, `xdl likes`, and `xdl tweet` all require `--db <database-path>`.
- Downloaded media is stored as BLOB data inside the `.db` file, not written directly to folders.
- `--output` and `--single` may still appear in some command help for compatibility, but they no longer select a storage mode.
- To obtain regular files, run `xdl export <database> --output <directory>` after downloading.
- The old `xdl gallery` command only prints a deprecation message; use `xdl serve <database>`.
- A `convert.py` source file remains in the repository, but `xdl convert` is not registered in the current CLI and must not be used as documented by older releases.

## Features

| Feature | Description |
| --- | --- |
| User media | Download images, GIFs, and videos from a user's timeline or Media tab |
| Liked media | Download media from tweets liked by the current account |
| Single or batch tweets | Accept one or more tweet IDs/URLs, or read them from a text file |
| SQLite gallery | Store media, users, tweets, thumbnails, cursors, and dedupe data in one `.db` file |
| Incremental and resumable | Later runs scan for new content by default and interrupted runs can resume |
| Media filtering | Filter by image/GIF, video, date range, retweets, and quoted tweets |
| Web gallery | Vue gallery with browsing, favorites, deletion, search, and maintenance tasks |
| XGAL export | Export or incrementally update a portable, read-only `.xgal` gallery |
| Database maintenance | Statistics, thumbnails, merge, folder import, file export, VACUUM, and metadata refresh |
| AI semantic search | CLIP-powered text-to-image search, image-to-image search, and semantic dedupe |
| Duplicate detection | SHA-256 exact matches, dHash perceptual matches, and CLIP semantic matches |

## Requirements

- Python 3.10+
- ffmpeg: optional, for video and GIF thumbnails
- AI extras: optional, for CLIP semantic search and semantic duplicate detection

## Installation

```bash
git clone https://github.com/CandyACE/x-downloader.git
cd x-downloader

python -m venv .venv

# Windows PowerShell
.\.venv\Scripts\Activate.ps1

# macOS / Linux
# source .venv/bin/activate

pip install -e .
```

Enable AI features:

```bash
pip install -e ".[ai]"
```

Install development dependencies:

```bash
pip install -e ".[dev]"
```

## Quick start

```bash
# 1. Save login cookies
xdl config --auth-token "your_auth_token" --ct0 "your_ct0"

# 2. Optional: explicitly create an empty database
xdl init-db gallery.db

# 3. Download user media
xdl user username --db gallery.db

# 4. Open the gallery
xdl serve gallery.db
```

`xdl user`, `xdl likes`, and `xdl tweet` automatically create the database when
it does not exist, so `xdl init-db` is not required before downloading.

## Getting cookies

1. Open [x.com](https://x.com) in your browser and sign in.
2. Open developer tools: **F12 → Application → Cookies → https://x.com**.
3. Copy the values of these cookies:

| Cookie | Purpose |
| --- | --- |
| `auth_token` | Login credential |
| `ct0` | CSRF credential |

Cookies are equivalent to login credentials. **Never share or commit them.**

You can also try automatic browser capture:

```bash
xdl config --login
```

This launches Chrome or Edge with a temporary browser profile and remains an
experimental feature.

## Configuration

### `.env` file

Create `.env` in the current working directory:

```env
X_AUTH_TOKEN=your_auth_token
X_CT0=your_ct0

# Optional
X_CONCURRENCY=5
X_PROXY=http://127.0.0.1:7890
X_VECTOR_MODE=true
```

### Configuration command

```bash
xdl config --auth-token "..." --ct0 "..."
xdl config --proxy "http://127.0.0.1:7890"
xdl config --concurrency 5
xdl config --vector-mode on
xdl config --notify
```

The configuration file is stored at:

```text
~/.x-downloader/config.json
```

Configuration priority:

```text
Environment variables > .env in the current directory > ~/.x-downloader/config.json > defaults
```

## Downloading media

### Download user media

```bash
# Incremental download by default
xdl user username --db gallery.db

# Query the profile Media tab only
xdl user username --media-only --db gallery.db

# Scan at most 100 tweets
xdl user username --limit 100 --db gallery.db

# Ignore incremental history and scan again
xdl user username --full --db gallery.db

# Inclusive date range
xdl user username --since 2026-01-01 --until 2026-06-30 --db gallery.db

# Images and GIFs only
xdl user username --image-only --db gallery.db

# Videos only
xdl user username --video-only --db gallery.db

# Exclude media from retweets and quoted tweets
xdl user username --no-retweets --no-quotes --db gallery.db

# Adjust page delay and print request diagnostics
xdl user username --scan-delay 2.0 --debug --db gallery.db
```

Notes:

- `--limit` limits scanned tweets, not downloaded files.
- `--media-only` uses the `UserMedia` endpoint. It is usually faster but excludes retweet media.
- The normal timeline and `--media-only` keep independent incremental/resume state.
- `--image-only` and `--video-only` cannot be used together.

### Download liked media

```bash
# Auto-detect the current account
xdl likes --db gallery.db

# Supply your username if auto-detection fails
xdl likes --me your_username --db gallery.db

# Limit the number of scanned tweets
xdl likes --limit 500 --db gallery.db

# Filter by date and media type
xdl likes --since 2026-01-01 --image-only --db gallery.db

# Force a complete rescan
xdl likes --full --db gallery.db
```

### Download one or more tweets

```bash
# Tweet ID
xdl tweet 1234567890 --db gallery.db

# Tweet URL
xdl tweet https://x.com/user/status/1234567890 --db gallery.db

# Multiple IDs or URLs
xdl tweet 1111111111 2222222222 3333333333 --db gallery.db

# Read one ID or URL per line
xdl tweet --file tweets.txt --db gallery.db

# Videos only
xdl tweet 1234567890 --video-only --db gallery.db
```

## Browsing and exporting galleries

### Browse a SQLite database

```bash
xdl serve gallery.db
xdl serve gallery.db --port 8080
```

The server listens on `127.0.0.1`, selects an available port by default, and
opens the browser automatically. Press `Ctrl+C` to stop it.

### Export regular files

```bash
xdl export gallery.db --output ./exported
```

This exports a copy from SQLite. It does not restore the old folder download mode.

### Export XGAL

```bash
# Creates gallery.xgal by default
xdl export-gallery gallery.db

# Choose an output file
xdl export-gallery gallery.db --output portable.xgal

# Merge newly added DB media into an existing XGAL
xdl export-gallery gallery.db --update portable.xgal

# Browse XGAL
xdl serve portable.xgal
```

`.xgal` is designed for portable, read-only browsing. Write operations in an
`.xgal` gallery do not modify the source file.

## Database management

```bash
# Create an empty database
xdl init-db gallery.db

# Replace an existing target
xdl init-db gallery.db --force

# Show statistics
xdl stats gallery.db

# Rebuild the cached user statistics
xdl rebuild-stats gallery.db

# Pre-generate thumbnails
xdl thumbs gallery.db
xdl thumbs gallery.db --workers 8

# Merge another database into the target
xdl merge-db --from other.db --to gallery.db

# Import a local folder and create a local gallery user
xdl import-folder ./pictures --db gallery.db --new-user \
  --display-name "Local album" --screen-name local

# Import into an existing user_id
xdl import-folder ./pictures --db gallery.db --user-id 123456789

# Import liked tweets from like.js in an X data archive
xdl import-archive /path/to/twitter-archive --db gallery.db

# Fill missing tweet text and timestamps
xdl refresh-tweets gallery.db

# Replace existing tweet text
xdl refresh-tweets gallery.db --update-existing

# Analyze and compact the database
xdl vacuum gallery.db
```

Stop `xdl serve` processes that are using the same database before running
`xdl vacuum`.

## AI search and duplicate detection

### Enable semantic search

```bash
pip install -e ".[ai]"
xdl config --vector-mode on
xdl compute-embeddings gallery.db
xdl serve gallery.db
```

The gallery can then perform text-to-image and image-to-image search. The first
model use may need to download model files.

### Detect duplicate media

```bash
# Show the complete duplicate report
xdl dedupe gallery.db

# Only compute missing hashes
xdl dedupe gallery.db --scan-only

# Exact matches only
xdl dedupe gallery.db --exact

# Perceptual matches only
xdl dedupe gallery.db --near --threshold 5

# Semantic matches; requires AI extras and image embeddings
xdl dedupe gallery.db --semantic --semantic-threshold 0.95

# Interactively review and delete duplicates
xdl dedupe gallery.db --delete

# Preview automatic deletion without changing the database
xdl dedupe gallery.db --yes --dry-run
```

Back up the `.db` file before automatic deletion.

## Diagnostics and GraphQL query IDs

```bash
# Check cookies, proxy settings, and API connectivity
xdl doctor

# Preview fetched query IDs
xdl update-ids --dry-run

# Fetch and save query IDs
xdl update-ids

# Save without confirmation
xdl update-ids --yes
```

After an X frontend update, stale GraphQL query IDs may cause `400` or `404`
responses. Run `xdl update-ids` first when this happens.

## Current CLI commands

This list comes from the commands actually registered in `xdl/cli.py`:

| Command | Purpose |
| --- | --- |
| `config` | Save cookies, proxy, concurrency, query IDs, notifications, and vector-search settings |
| `doctor` | Diagnose credentials and connectivity |
| `update-ids` | Update X GraphQL query IDs |
| `init-db` | Create an empty SQLite gallery |
| `user` | Download user media |
| `likes` | Download liked media |
| `tweet` | Download media from one or more tweets |
| `serve` | Browse a `.db` or `.xgal` file |
| `stats` | Show database statistics |
| `rebuild-stats` | Rebuild cached user statistics |
| `thumbs` | Generate thumbnails |
| `import-archive` | Import liked tweets from an X data archive |
| `import-folder` | Import a local folder into SQLite |
| `merge-db` | Merge SQLite databases |
| `refresh-tweets` | Refresh tweet text and timestamps |
| `compute-embeddings` | Compute CLIP image embeddings |
| `dedupe` | Detect and delete duplicate media |
| `export` | Export database media to regular folders |
| `export-gallery` | Export or update `.xgal` |
| `vacuum` | Analyze and compact a database |
| `gallery` | Deprecated compatibility command |

Use built-in help for the authoritative option list:

```bash
xdl --help
xdl <command> --help
```

## Proxy support

```env
# HTTP/HTTPS
X_PROXY=http://127.0.0.1:7890

# SOCKS5
X_PROXY=socks5://127.0.0.1:1080

# Authenticated proxy
X_PROXY=socks5://user:password@127.0.0.1:1080
```

## Troubleshooting

| Symptom | Resolution |
| --- | --- |
| Missing `--db` | Add `--db gallery.db` to `user`, `likes`, or `tweet` |
| `401 Unauthorized` | Copy fresh `auth_token` and `ct0` values from a signed-in `x.com` session |
| `403 Forbidden` | Verify that the cookies came from `x.com` and the account is still signed in |
| GraphQL returns `400/404` | Run `xdl update-ids` |
| Liked-account auto-detection fails | Use `xdl likes --me your_username --db gallery.db` |
| Video/GIF thumbnails are missing | Install ffmpeg and run `xdl thumbs gallery.db` |
| AI search is unavailable | Install `.[ai]`, enable vector mode, and run `compute-embeddings` |
| Regular files are needed | Download into the DB, then run `xdl export` |
| `xdl convert` is missing | It is not registered; use `import-folder` or `export` |

## Development and validation

```bash
pip install -e ".[dev]"
ruff check .
pytest -v
```

For AI-related development:

```bash
pip install -e ".[dev,ai]"
```

The gallery source is under `frontend/`, and its build output is written to
`xdl/static/dist/`:

```bash
cd frontend
npm ci
npm run build
```

## Project structure

```text
x-downloader/
├── xdl/
│   ├── cli.py              # CLI registration entry point
│   ├── commands/           # Click subcommands
│   ├── client.py           # Async X GraphQL client
│   ├── downloader.py       # Async download scheduling
│   ├── media_parser.py     # Media parsing and normalization
│   ├── store.py            # SQLite media, state, vector, and dedupe storage
│   ├── serve.py            # Local gallery server and REST API
│   ├── format/             # XGAL reader and writer
│   └── static/dist/        # Packaged gallery frontend
├── frontend/               # Vue / Vite gallery source
├── tests/                  # pytest test suite
├── pyproject.toml
└── README.md
```

## Disclaimer

- Cookies expire; protect and refresh them when needed.
- Keep concurrency and page delay reasonable to reduce rate-limit risk.
- Download only content that you are allowed to access and retain.
- This project is intended for personal learning and archiving. Follow X's
  terms of service and applicable laws.

## License

MIT. See [LICENSE](LICENSE).
