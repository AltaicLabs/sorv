# sörv

Zero-setup local network HTTP server for rendering Markdown files as clean HTML pages and browsing folders.

## Installation

### With `uv` (recommended)

```bash
uv tool install git+https://github.com/AltaicLabs/sorv.git
```

Run once without installing:

```bash
uvx --from git+https://github.com/AltaicLabs/sorv.git sörv /path/to/folder
```

### With `pip`

```bash
pip install git+https://github.com/AltaicLabs/sorv.git
```

### From a local checkout

```bash
uv tool install --editable .
# or:
pip install -e .
```

Both `sörv` and `sorv` commands are installed.

## Usage

Serve the current directory:

```bash
sörv
```

Serve a specific folder (shows a sortable directory listing, defaulting to newest first with folders always on top; `.md` files open rendered, other files are served directly to the browser):

```bash
sörv /path/to/folder
```

Serve a single Markdown file:

```bash
sörv /path/to/file.md
```

### Options

- `-H, --host` — Address to bind (default: `0.0.0.0`)
- `-p, --port` — Port to listen on (default: `8080`)
- `-a, --all` — Include dotfiles and hidden directories in folder listings

## License

Licensed under the GNU General Public License v3.0 or later (`GPL-3.0-or-later`). See [LICENSE](LICENSE) for the full text.
