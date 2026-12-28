# sörv

Zero-setup local network HTTP server for rendering Markdown files as clean HTML pages and browsing folders.

## Requirements

- Python 3.9+
- `markdown`
- `pygments` (for fenced code syntax highlighting)

## Usage

Serve the current directory:

```bash
./sorv.py
```

Serve a specific folder (shows a directory listing; `.md` files open rendered, other files are served directly to the browser):

```bash
./sorv.py /path/to/folder
```

Serve a single Markdown file:

```bash
./sorv.py /path/to/file.md
```

### Options

- `-H, --host` — Address to bind (default: `0.0.0.0`)
- `-p, --port` — Port to listen on (default: `8080`)
- `-a, --all` — Include dotfiles and hidden directories in folder listings
