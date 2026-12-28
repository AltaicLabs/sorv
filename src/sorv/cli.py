#!/usr/bin/env python3
"""Serve a Markdown file or a folder over HTTP on the local network."""

from __future__ import annotations

import argparse
import datetime as dt
import errno
import html
import mimetypes
import os
import posixpath
import re
import socket
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import markdown
from pygments.formatters import HtmlFormatter

MARKDOWN_SUFFIXES = {".md", ".markdown", ".mdown", ".mkd"}
MAX_PORT_ATTEMPTS = 10

LIGHT_PYGMENTS = HtmlFormatter(style="default", nowrap=False).get_style_defs(".codehilite")
DARK_PYGMENTS = HtmlFormatter(style="monokai", nowrap=False).get_style_defs(
    ':root[data-theme="dark"] .codehilite'
)
DARK_PYGMENTS_AUTO = HtmlFormatter(style="monokai", nowrap=False).get_style_defs(".codehilite")

COMMON_CSS = """
    :root {{
      color-scheme: light dark;
      --bg: #f8f9fb;
      --surface: #ffffff;
      --surface-muted: #f1f4f9;
      --border: #dfe4ec;
      --text: #1c2430;
      --text-muted: #5b6677;
      --heading: #0f172a;
      --accent: #1d4ed8;
      --accent-soft: #eff6ff;
      --code-bg: #f3f5f8;
      --table-stripe: #f8fafc;
      --shadow: 0 1px 3px rgba(15, 23, 42, 0.05), 0 8px 24px rgba(15, 23, 42, 0.04);
    }}

    @media (prefers-color-scheme: dark) {{
      :root:not([data-theme="light"]) {{
        --bg: #0f141c;
        --surface: #151c26;
        --surface-muted: #1b2431;
        --border: #2a3444;
        --text: #dce3ee;
        --text-muted: #93a1b5;
        --heading: #f3f6fb;
        --accent: #60a5fa;
        --accent-soft: rgba(96, 165, 250, 0.14);
        --code-bg: #1e2736;
        --table-stripe: #18202c;
        --shadow: 0 1px 3px rgba(0, 0, 0, 0.35), 0 10px 28px rgba(0, 0, 0, 0.25);
      }}
    }}

    :root[data-theme="dark"] {{
      --bg: #0f141c;
      --surface: #151c26;
      --surface-muted: #1b2431;
      --border: #2a3444;
      --text: #dce3ee;
      --text-muted: #93a1b5;
      --heading: #f3f6fb;
      --accent: #60a5fa;
      --accent-soft: rgba(96, 165, 250, 0.14);
      --code-bg: #1e2736;
      --table-stripe: #18202c;
      --shadow: 0 1px 3px rgba(0, 0, 0, 0.35), 0 10px 28px rgba(0, 0, 0, 0.25);
    }}

    * {{
      box-sizing: border-box;
    }}

    html {{
      scroll-behavior: smooth;
    }}

    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
      font-size: 16px;
      line-height: 1.68;
      color: var(--text);
      background: var(--bg);
      -webkit-font-smoothing: antialiased;
    }}

    .topbar {{
      position: sticky;
      top: 0;
      z-index: 20;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 1rem;
      padding: 0.7rem 1.25rem;
      background: var(--surface);
      border-bottom: 1px solid var(--border);
    }}

    .topbar-left {{
      display: flex;
      align-items: center;
      gap: 0.65rem;
      min-width: 0;
    }}

    .badge {{
      display: inline-block;
      padding: 0.18rem 0.55rem;
      font-size: 0.72rem;
      font-weight: 600;
      letter-spacing: 0.03em;
      text-transform: uppercase;
      color: var(--accent);
      background: var(--accent-soft);
      border-radius: 999px;
      white-space: nowrap;
      text-decoration: none;
    }}

    .breadcrumbs {{
      font-size: 0.88rem;
      font-weight: 500;
      color: var(--text-muted);
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }}

    .breadcrumbs a {{
      color: var(--text-muted);
      text-decoration: none;
    }}

    .breadcrumbs a:hover {{
      color: var(--accent);
      text-decoration: underline;
    }}

    .breadcrumbs .sep {{
      margin: 0 0.35rem;
      opacity: 0.55;
    }}

    .topbar-actions {{
      display: flex;
      align-items: center;
      gap: 0.5rem;
      flex-shrink: 0;
    }}

    .btn {{
      appearance: none;
      border: 1px solid var(--border);
      background: var(--surface-muted);
      color: var(--text);
      font: inherit;
      font-size: 0.82rem;
      font-weight: 500;
      padding: 0.35rem 0.7rem;
      border-radius: 6px;
      cursor: pointer;
      text-decoration: none;
      transition: background 0.15s ease, border-color 0.15s ease;
    }}

    .btn:hover {{
      border-color: var(--accent);
      color: var(--accent);
    }}
"""

THEME_SCRIPT = """
    (function () {
      const root = document.documentElement;
      const btn = document.getElementById("theme-btn");
      const saved = localStorage.getItem("sorv-theme");
      if (saved === "light" || saved === "dark") {
        root.setAttribute("data-theme", saved);
      }
      function effectiveTheme() {
        const attr = root.getAttribute("data-theme");
        if (attr) return attr;
        return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
      }
      function syncLabel() {
        btn.textContent = effectiveTheme() === "dark" ? "Light" : "Dark";
      }
      syncLabel();
      btn.addEventListener("click", function () {
        const next = effectiveTheme() === "dark" ? "light" : "dark";
        root.setAttribute("data-theme", next);
        localStorage.setItem("sorv-theme", next);
        syncLabel();
      });
    })();
"""

MARKDOWN_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{title}</title>
  <style>
    {common_css}

    .layout {{
      max-width: 1280px;
      margin: 0 auto;
      padding: 2rem 1.25rem 4rem;
      display: grid;
      grid-template-columns: 260px minmax(0, 1fr);
      gap: 2rem;
      align-items: start;
    }}

    .sidebar {{
      position: sticky;
      top: 4.5rem;
      max-height: calc(100vh - 5.5rem);
      overflow-y: auto;
      padding-right: 0.5rem;
    }}

    .toc-title {{
      font-size: 0.75rem;
      font-weight: 700;
      letter-spacing: 0.06em;
      text-transform: uppercase;
      color: var(--text-muted);
      margin: 0 0 0.75rem;
    }}

    .toc ul {{
      list-style: none;
      margin: 0;
      padding: 0;
    }}

    .toc ul ul {{
      padding-left: 0.9rem;
      margin-top: 0.2rem;
    }}

    .toc li {{
      margin: 0.18rem 0;
    }}

    .toc a {{
      display: block;
      padding: 0.22rem 0.5rem;
      font-size: 0.86rem;
      line-height: 1.4;
      color: var(--text-muted);
      text-decoration: none;
      border-left: 2px solid transparent;
      border-radius: 0 4px 4px 0;
      transition: color 0.12s ease, background 0.12s ease, border-color 0.12s ease;
    }}

    .toc a:hover {{
      color: var(--heading);
      background: var(--surface-muted);
    }}

    .toc a.active {{
      color: var(--accent);
      border-left-color: var(--accent);
      background: var(--accent-soft);
      font-weight: 500;
    }}

    .article {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      box-shadow: var(--shadow);
      padding: 2.5rem 2.75rem;
      min-width: 0;
    }}

    .article h1,
    .article h2,
    .article h3,
    .article h4 {{
      color: var(--heading);
      line-height: 1.28;
      scroll-margin-top: 4.5rem;
    }}

    .article h1 {{
      font-size: 2rem;
      margin: 0 0 0.75rem;
      letter-spacing: -0.02em;
    }}

    .article h2 {{
      font-size: 1.42rem;
      margin: 2.35rem 0 0.85rem;
      padding-bottom: 0.4rem;
      border-bottom: 1px solid var(--border);
    }}

    .article h3 {{
      font-size: 1.12rem;
      margin: 1.65rem 0 0.6rem;
    }}

    .article p {{
      margin: 0 0 1rem;
    }}

    .article hr {{
      border: 0;
      border-top: 1px solid var(--border);
      margin: 1.8rem 0;
    }}

    .article a {{
      color: var(--accent);
      text-decoration: none;
    }}

    .article a:hover {{
      text-decoration: underline;
    }}

    .article ul,
    .article ol {{
      margin: 0 0 1rem;
      padding-left: 1.4rem;
    }}

    .article li {{
      margin: 0.35rem 0;
    }}

    .article li > ul,
    .article li > ol {{
      margin: 0.35rem 0 0.25rem;
    }}

    .article code {{
      font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", monospace;
      font-size: 0.88em;
      background: var(--code-bg);
      padding: 0.14em 0.38em;
      border-radius: 5px;
      word-break: break-word;
    }}

    .article pre {{
      margin: 0 0 1.25rem;
      padding: 1rem 1.15rem;
      background: var(--code-bg);
      border: 1px solid var(--border);
      border-radius: 8px;
      overflow-x: auto;
      line-height: 1.5;
    }}

    .article pre code {{
      background: transparent;
      padding: 0;
      font-size: 0.86rem;
      word-break: normal;
    }}

    .codehilite {{
      margin: 0 0 1.25rem;
      border-radius: 8px;
      overflow: hidden;
    }}

    .codehilite pre {{
      margin: 0;
      border-radius: 8px;
    }}

    .table-wrap {{
      width: 100%;
      overflow-x: auto;
      margin: 1rem 0 1.4rem;
      border: 1px solid var(--border);
      border-radius: 8px;
    }}

    .article table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 0.91rem;
      line-height: 1.5;
    }}

    .article thead {{
      background: var(--surface-muted);
    }}

    .article th,
    .article td {{
      padding: 0.7rem 0.85rem;
      text-align: left;
      vertical-align: top;
      border-bottom: 1px solid var(--border);
    }}

    .article th {{
      font-weight: 600;
      color: var(--heading);
      white-space: nowrap;
    }}

    .article tbody tr:last-child td {{
      border-bottom: none;
    }}

    .article tbody tr:nth-child(even) {{
      background: var(--table-stripe);
    }}

    .article blockquote {{
      margin: 1rem 0 1.25rem;
      padding: 0.75rem 1.1rem;
      border-left: 3px solid var(--accent);
      background: var(--surface-muted);
      border-radius: 0 6px 6px 0;
      color: var(--text-muted);
    }}

    .article blockquote p:last-child {{
      margin-bottom: 0;
    }}

    {light_pygments}
    {dark_pygments}
    @media (prefers-color-scheme: dark) {{
      :root:not([data-theme="light"]) .codehilite pre {{
        background: #1e2736;
        color: #f8f8f2;
      }}
      {dark_pygments_auto_wrapped}
    }}

    @media (max-width: 960px) {{
      .layout {{
        grid-template-columns: 1fr;
        padding: 1.25rem 0.9rem 3rem;
        gap: 1.25rem;
      }}

      .sidebar {{
        position: static;
        max-height: none;
        background: var(--surface);
        border: 1px solid var(--border);
        border-radius: 10px;
        padding: 1rem 1.15rem;
      }}

      .article {{
        padding: 1.6rem 1.25rem;
      }}

      .article h1 {{
        font-size: 1.6rem;
      }}
    }}

    @media print {{
      .topbar,
      .sidebar {{
        display: none !important;
      }}

      body {{
        background: #fff;
        color: #000;
      }}

      .layout {{
        display: block;
        max-width: none;
        padding: 0;
      }}

      .article {{
        border: none;
        box-shadow: none;
        padding: 0;
      }}
    }}
  </style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-left">
      <a class="badge" href="{home_href}">{badge}</a>
      <span class="breadcrumbs">{breadcrumbs}</span>
    </div>
    <div class="topbar-actions">
      <a class="btn" href="{raw_href}">Raw MD</a>
      <button class="btn" type="button" id="print-btn" onclick="window.print()">Print</button>
      <button class="btn" type="button" id="theme-btn" aria-label="Toggle color theme">Theme</button>
    </div>
  </header>

  <div class="layout">
    <aside class="sidebar">
      <p class="toc-title">Contents</p>
      <nav class="toc" aria-label="Table of contents">
        {toc}
      </nav>
    </aside>

    <main class="article">
      {body}
    </main>
  </div>

  <script>
    {theme_script}
    (function () {{
      const tocLinks = Array.from(document.querySelectorAll(".toc a"));
      const headings = tocLinks
        .map((a) => document.getElementById(a.getAttribute("href").slice(1)))
        .filter(Boolean);

      if ("IntersectionObserver" in window && headings.length) {{
        const observer = new IntersectionObserver(
          (entries) => {{
            const visible = entries.filter((e) => e.isIntersecting);
            if (!visible.length) return;
            const id = visible[0].target.id;
            tocLinks.forEach((a) => {{
              a.classList.toggle("active", a.getAttribute("href") === "#" + id);
            }});
          }},
          {{ rootMargin: "-72px 0px -70% 0px", threshold: 0 }}
        );
        headings.forEach((h) => observer.observe(h));
      }}
    }})();
  </script>
</body>
</html>
"""

DIR_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{title}</title>
  <style>
    {common_css}

    .container {{
      max-width: 980px;
      margin: 0 auto;
      padding: 2rem 1.25rem 4rem;
    }}

    .panel {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      box-shadow: var(--shadow);
      overflow: hidden;
    }}

    .panel-head {{
      padding: 1.25rem 1.5rem;
      border-bottom: 1px solid var(--border);
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      gap: 1rem;
      flex-wrap: wrap;
    }}

    .panel-head h1 {{
      margin: 0;
      font-size: 1.35rem;
      color: var(--heading);
      word-break: break-word;
    }}

    .panel-meta {{
      font-size: 0.85rem;
      color: var(--text-muted);
    }}

    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 0.93rem;
    }}

    thead {{
      background: var(--surface-muted);
    }}

    th,
    td {{
      padding: 0.65rem 1rem;
      text-align: left;
      border-bottom: 1px solid var(--border);
      vertical-align: middle;
    }}

    th {{
      font-size: 0.78rem;
      font-weight: 700;
      letter-spacing: 0.04em;
      text-transform: uppercase;
      color: var(--text-muted);
    }}

    th a.sort-link {{
      display: inline-flex;
      align-items: center;
      gap: 0.3rem;
      color: inherit;
      text-decoration: none;
    }}

    th a.sort-link:hover,
    th a.sort-link.active {{
      color: var(--accent);
    }}

    th.col-size a.sort-link {{
      justify-content: flex-end;
    }}

    .sort-arrow {{
      font-size: 0.75rem;
      opacity: 0.85;
    }}

    tbody tr:last-child td {{
      border-bottom: none;
    }}

    tbody tr:hover {{
      background: var(--surface-muted);
    }}

    .col-size,
    .col-mtime {{
      white-space: nowrap;
      color: var(--text-muted);
      font-size: 0.86rem;
    }}

    .col-size {{
      text-align: right;
      font-variant-numeric: tabular-nums;
      width: 110px;
    }}

    .col-mtime {{
      width: 170px;
    }}

    .entry-link {{
      display: inline-flex;
      align-items: center;
      gap: 0.55rem;
      color: var(--heading);
      text-decoration: none;
      font-weight: 500;
      word-break: break-word;
    }}

    .entry-link:hover {{
      color: var(--accent);
      text-decoration: underline;
    }}

    .kind {{
      display: inline-block;
      min-width: 2.3rem;
      text-align: center;
      padding: 0.1rem 0.35rem;
      font-size: 0.68rem;
      font-weight: 700;
      letter-spacing: 0.03em;
      text-transform: uppercase;
      border-radius: 4px;
      background: var(--surface-muted);
      color: var(--text-muted);
      border: 1px solid var(--border);
      flex-shrink: 0;
    }}

    .kind.dir {{
      background: var(--accent-soft);
      color: var(--accent);
      border-color: transparent;
    }}

    .kind.md {{
      background: rgba(16, 185, 129, 0.14);
      color: #059669;
      border-color: transparent;
    }}

    :root[data-theme="dark"] .kind.md {{
      color: #34d399;
    }}

    @media (prefers-color-scheme: dark) {{
      :root:not([data-theme="light"]) .kind.md {{
        color: #34d399;
      }}
    }}

    .empty {{
      padding: 2.5rem 1.5rem;
      text-align: center;
      color: var(--text-muted);
    }}

    @media (max-width: 680px) {{
      .col-mtime {{
        display: none;
      }}

      .panel-head {{
        padding: 1rem;
      }}

      th,
      td {{
        padding: 0.6rem 0.75rem;
      }}
    }}
  </style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-left">
      <a class="badge" href="/">Folder</a>
      <span class="breadcrumbs">{breadcrumbs}</span>
    </div>
    <div class="topbar-actions">
      <button class="btn" type="button" id="theme-btn" aria-label="Toggle color theme">Theme</button>
    </div>
  </header>

  <main class="container">
    <section class="panel">
      <div class="panel-head">
        <h1>{heading}</h1>
        <span class="panel-meta">{summary}</span>
      </div>
      {content}
    </section>
  </main>

  <script>
    {theme_script}
  </script>
</body>
</html>
"""


def is_markdown(path: Path) -> bool:
    return path.suffix.lower() in MARKDOWN_SUFFIXES


def format_size(num_bytes: int) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    value = float(num_bytes)
    for unit in units:
        if value < 1024 or unit == units[-1]:
            return f"{int(value)} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{num_bytes} B"


def format_mtime(timestamp: float) -> str:
    return dt.datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M")


def build_breadcrumbs(root_name: str, rel_parts: tuple[str, ...], is_dir: bool) -> str:
    items = [f'<a href="/">{html.escape(root_name)}</a>']
    href_parts: list[str] = []
    for idx, part in enumerate(rel_parts):
        href_parts.append(urllib.parse.quote(part))
        is_last = idx == len(rel_parts) - 1
        if is_last and not is_dir:
            items.append(html.escape(part))
        else:
            href = "/" + "/".join(href_parts) + "/"
            items.append(f'<a href="{href}">{html.escape(part)}</a>')
    return '<span class="sep">/</span>'.join(items)


def render_markdown_page(
    md_path: Path,
    *,
    root_name: str,
    rel_parts: tuple[str, ...] | None,
    raw_href: str,
) -> bytes:
    raw = md_path.read_text(encoding="utf-8")
    md = markdown.Markdown(
        extensions=[
            "tables",
            "fenced_code",
            "codehilite",
            "toc",
            "sane_lists",
            "smarty",
        ],
        extension_configs={
            "codehilite": {"guess_lang": False, "css_class": "codehilite"},
            "toc": {"toc_depth": "2-3", "permalink": False},
        },
    )
    body = md.convert(raw)
    body = re.sub(r"(<table\b[^>]*>.*?</table>)", r'<div class="table-wrap">\1</div>', body, flags=re.S)

    match = re.search(r"^#\s+(.+)$", raw, flags=re.M)
    title = html.escape(match.group(1).strip()) if match else html.escape(md_path.name)

    dark_auto = "\n".join(
        f':root:not([data-theme="light"]) {line}' if line.startswith(".codehilite") else line
        for line in DARK_PYGMENTS_AUTO.splitlines()
    )

    if rel_parts is None:
        badge = "Report"
        breadcrumbs = html.escape(md_path.name)
    else:
        badge = "Folder"
        breadcrumbs = build_breadcrumbs(root_name, rel_parts, is_dir=False)

    page = MARKDOWN_TEMPLATE.format(
        title=title,
        common_css=COMMON_CSS.format(),
        home_href="/",
        badge=badge,
        breadcrumbs=breadcrumbs,
        raw_href=raw_href,
        toc=md.toc,
        body=body,
        light_pygments=LIGHT_PYGMENTS,
        dark_pygments=DARK_PYGMENTS,
        dark_pygments_auto_wrapped=dark_auto,
        theme_script=THEME_SCRIPT,
    )
    return page.encode("utf-8")


def render_directory_page(
    dir_path: Path,
    *,
    root_name: str,
    rel_parts: tuple[str, ...],
    show_hidden: bool,
    sort_by: str = "mtime",
    order: str = "desc",
) -> bytes:
    if sort_by not in ("name", "size", "mtime"):
        sort_by = "mtime"
    if order not in ("asc", "desc"):
        order = "asc" if sort_by == "name" else "desc"

    entries: list[tuple[bool, str, Path, os.stat_result]] = []
    with os.scandir(dir_path) as it:
        for entry in it:
            if not show_hidden and entry.name.startswith("."):
                continue
            try:
                st = entry.stat()
                is_dir = entry.is_dir()
            except OSError:
                continue
            entries.append((is_dir, entry.name.lower(), Path(entry.path), st))

    reverse = order == "desc"
    if sort_by == "name":
        entries.sort(key=lambda item: item[1], reverse=reverse)
    elif sort_by == "size":
        entries.sort(key=lambda item: (item[3].st_size, item[1]), reverse=reverse)
    else:  # mtime
        entries.sort(key=lambda item: (item[3].st_mtime, item[1]), reverse=reverse)

    # Always keep directories first regardless of active sort column/order.
    entries.sort(key=lambda item: 0 if item[0] else 1)

    def sort_header(key: str, label: str, css_class: str = "") -> str:
        is_active = sort_by == key
        if is_active:
            next_order = "asc" if order == "desc" else "desc"
            arrow = "↓" if order == "desc" else "↑"
            arrow_html = f'<span class="sort-arrow" aria-hidden="true">{arrow}</span>'
            active_cls = " active"
            aria_sort = "descending" if order == "desc" else "ascending"
        else:
            next_order = "asc" if key == "name" else "desc"
            arrow_html = ""
            active_cls = ""
            aria_sort = "none"
        th_cls = f' class="{css_class}"' if css_class else ""
        return (
            f'<th{th_cls} aria-sort="{aria_sort}">'
            f'<a class="sort-link{active_cls}" href="?sort={key}&amp;order={next_order}">'
            f"{label}{arrow_html}</a></th>"
        )

    rows: list[str] = []
    if rel_parts:
        parent_href = "../"
        rows.append(
            "<tr>"
            f'<td><a class="entry-link" href="{parent_href}">'
            '<span class="kind dir">dir</span>..</a></td>'
            '<td class="col-size">—</td>'
            '<td class="col-mtime">—</td>'
            "</tr>"
        )

    for is_dir, _, item_path, st in entries:
        name = item_path.name
        quoted = urllib.parse.quote(name)
        if is_dir:
            href = quoted + "/"
            label = name + "/"
            badge = '<span class="kind dir">dir</span>'
            size_str = "—"
        elif is_markdown(item_path):
            href = quoted
            label = name
            badge = '<span class="kind md">md</span>'
            size_str = format_size(st.st_size)
        else:
            ext = item_path.suffix.lstrip(".").lower()[:4] or "file"
            href = quoted
            label = name
            badge = f'<span class="kind">{html.escape(ext)}</span>'
            size_str = format_size(st.st_size)

        rows.append(
            "<tr>"
            f'<td><a class="entry-link" href="{href}">{badge}{html.escape(label)}</a></td>'
            f'<td class="col-size">{size_str}</td>'
            f'<td class="col-mtime">{format_mtime(st.st_mtime)}</td>'
            "</tr>"
        )

    if rows:
        header_row = (
            sort_header("name", "Name")
            + sort_header("size", "Size", "col-size")
            + sort_header("mtime", "Modified", "col-mtime")
        )
        content = (
            "<table>"
            f"<thead><tr>{header_row}</tr></thead>"
            f"<tbody>{''.join(rows)}</tbody>"
            "</table>"
        )
    else:
        content = '<p class="empty">This folder is empty.</p>'

    dir_count = sum(1 for item in entries if item[0])
    file_count = len(entries) - dir_count
    parts = []
    if dir_count:
        parts.append(f"{dir_count} folder{'s' if dir_count != 1 else ''}")
    if file_count:
        parts.append(f"{file_count} file{'s' if file_count != 1 else ''}")
    summary = ", ".join(parts) if parts else "Empty"

    heading = "/" + "/".join(rel_parts) if rel_parts else root_name
    title = f"Index of {heading}"
    page = DIR_TEMPLATE.format(
        title=html.escape(title),
        common_css=COMMON_CSS.format(),
        breadcrumbs=build_breadcrumbs(root_name, rel_parts, is_dir=True),
        heading=html.escape(heading),
        summary=html.escape(summary),
        content=content,
        theme_script=THEME_SCRIPT,
    )
    return page.encode("utf-8")


def guess_content_type(path: Path) -> str:
    if is_markdown(path):
        return "text/markdown; charset=utf-8"
    mime, _ = mimetypes.guess_type(str(path))
    if mime is None:
        return "application/octet-stream"
    if mime.startswith("text/") or mime in ("application/json", "application/xml", "application/javascript"):
        return f"{mime}; charset=utf-8"
    return mime


def detect_lan_ip() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 80))
            return sock.getsockname()[0]
    except OSError:
        return None


def make_handler(target: Path, show_hidden: bool) -> type[BaseHTTPRequestHandler]:
    root = target.resolve()
    is_single_file = root.is_file()
    root_name = root.name or str(root)

    class SorvHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self._handle(send_body=True)

        def do_HEAD(self) -> None:
            self._handle(send_body=False)

        def _send_bytes(self, content: bytes, content_type: str, send_body: bool) -> None:
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            if send_body:
                self.wfile.write(content)

        def _handle(self, *, send_body: bool) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            raw_path = urllib.parse.unquote(parsed.path)
            query = urllib.parse.parse_qs(parsed.query)

            if raw_path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
                return

            if is_single_file:
                self._handle_single_file(raw_path, query, send_body=send_body)
            else:
                self._handle_directory(raw_path, parsed.path, query, send_body=send_body)

        def _handle_single_file(
            self,
            raw_path: str,
            query: dict[str, list[str]],
            *,
            send_body: bool,
        ) -> None:
            if raw_path == "/raw" or ("raw" in query and raw_path in ("/", "/index.html")):
                try:
                    content = root.read_bytes()
                except FileNotFoundError:
                    self.send_error(404, "Source file not found")
                    return
                self._send_bytes(content, guess_content_type(root), send_body)
                return

            if raw_path in ("/", "/index.html"):
                try:
                    if is_markdown(root):
                        content = render_markdown_page(
                            root,
                            root_name=root_name,
                            rel_parts=None,
                            raw_href="/raw",
                        )
                        content_type = "text/html; charset=utf-8"
                    else:
                        content = root.read_bytes()
                        content_type = guess_content_type(root)
                except FileNotFoundError:
                    self.send_error(404, "Source file not found")
                    return
                self._send_bytes(content, content_type, send_body)
                return

            self.send_error(404, "Not found")

        def _handle_directory(
            self,
            raw_path: str,
            orig_path: str,
            query: dict[str, list[str]],
            *,
            send_body: bool,
        ) -> None:
            normalized = posixpath.normpath(raw_path).lstrip("/")
            if normalized == ".":
                normalized = ""

            candidate = (root / normalized).resolve()
            try:
                rel = candidate.relative_to(root)
            except ValueError:
                self.send_error(403, "Forbidden")
                return

            if not candidate.exists():
                self.send_error(404, "Not found")
                return

            if not show_hidden and any(part.startswith(".") for part in rel.parts):
                self.send_error(403, "Forbidden")
                return

            if candidate.is_dir():
                if not orig_path.endswith("/"):
                    self.send_response(301)
                    self.send_header("Location", orig_path + "/")
                    self.end_headers()
                    return
                sort_by = query.get("sort", ["mtime"])[0].lower()
                order = query.get("order", [""])[0].lower()
                if not order:
                    order = "asc" if sort_by == "name" else "desc"
                try:
                    content = render_directory_page(
                        candidate,
                        root_name=root_name,
                        rel_parts=rel.parts,
                        show_hidden=show_hidden,
                        sort_by=sort_by,
                        order=order,
                    )
                except PermissionError:
                    self.send_error(403, "Permission denied")
                    return
                self._send_bytes(content, "text/html; charset=utf-8", send_body)
                return

            if candidate.is_file():
                try:
                    if is_markdown(candidate) and "raw" not in query:
                        raw_href = urllib.parse.quote(candidate.name) + "?raw=1"
                        content = render_markdown_page(
                            candidate,
                            root_name=root_name,
                            rel_parts=rel.parts,
                            raw_href=raw_href,
                        )
                        content_type = "text/html; charset=utf-8"
                    else:
                        content = candidate.read_bytes()
                        content_type = guess_content_type(candidate)
                except PermissionError:
                    self.send_error(403, "Permission denied")
                    return
                except FileNotFoundError:
                    self.send_error(404, "Not found")
                    return
                self._send_bytes(content, content_type, send_body)
                return

            self.send_error(404, "Not found")

        def log_message(self, format: str, *args: object) -> None:
            print(f"[{self.address_string()}] {format % args}", flush=True)

    return SorvHandler


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Serve a Markdown file (rendered) or a folder (with rendered Markdown files) over HTTP."
    )
    parser.add_argument(
        "path",
        nargs="?",
        default=".",
        help="Path to a file or directory to serve (default: current directory).",
    )
    parser.add_argument(
        "-H",
        "--host",
        default="0.0.0.0",
        help="Interface/address to bind (default: 0.0.0.0).",
    )
    parser.add_argument(
        "-p",
        "--port",
        type=int,
        default=8080,
        help="Port to listen on (default: 8080).",
    )
    parser.add_argument(
        "-a",
        "--all",
        action="store_true",
        help="Show dotfiles and hidden directories in folder listings.",
    )
    return parser.parse_args()


def bind_server(
    host: str,
    start_port: int,
    handler: type[BaseHTTPRequestHandler],
    max_attempts: int = MAX_PORT_ATTEMPTS,
) -> tuple[ThreadingHTTPServer, int]:
    """Bind to start_port, trying subsequent ports up to max_attempts times if busy."""
    if not (1 <= start_port <= 65535):
        raise ValueError(f"Port must be between 1 and 65535 (got {start_port}).")

    tried: list[int] = []
    for offset in range(max_attempts):
        port = start_port + offset
        if port > 65535:
            break
        tried.append(port)
        try:
            server = ThreadingHTTPServer((host, port), handler)
            if offset > 0:
                print(
                    f"Note: port {start_port} was in use; using port {port} instead.",
                    file=sys.stderr,
                    flush=True,
                )
            return server, port
        except OSError as exc:
            if exc.errno == errno.EADDRINUSE:
                continue
            if exc.errno == errno.EACCES:
                print(
                    f"Error: permission denied to bind {host}:{port}.\n"
                    "Ports below 1024 require elevated privileges. "
                    "Choose a higher port with: sörv -p 8080",
                    file=sys.stderr,
                )
                raise SystemExit(1)
            print(
                f"Error: could not bind to {host}:{port} ({exc.strerror or exc}).\n"
                "Check the address/port and try again, e.g.: sörv -H 0.0.0.0 -p 8080",
                file=sys.stderr,
            )
            raise SystemExit(1)

    port_range = f"{tried[0]}–{tried[-1]}" if len(tried) > 1 else str(tried[0])
    print(
        f"Error: could not find an available port on {host} after trying "
        f"{len(tried)} port{'s' if len(tried) != 1 else ''} ({port_range}).\n"
        "All attempted ports are already in use.\n"
        "Specify a different port with:\n"
        "  sörv --port <PORT>   (or: sörv -p <PORT>)",
        file=sys.stderr,
    )
    raise SystemExit(1)


def main() -> int:
    args = parse_args()
    target = Path(args.path).expanduser().resolve()
    if not target.exists():
        print(f"Error: path does not exist: {target}", file=sys.stderr)
        return 1

    handler = make_handler(target, show_hidden=args.all)
    try:
        server, port = bind_server(args.host, args.port, handler)
    except ValueError as exc:
        print(
            f"Error: {exc}\nSpecify a valid port with: sörv --port <PORT>",
            file=sys.stderr,
        )
        return 1

    kind = "folder" if target.is_dir() else "file"
    print(f"Serving {kind} {target} on http://{args.host}:{port}/", flush=True)
    if args.host == "0.0.0.0":
        lan_ip = detect_lan_ip()
        if lan_ip:
            print(f"LAN URL:   http://{lan_ip}:{port}/", flush=True)
        print(f"Local URL: http://localhost:{port}/", flush=True)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.", flush=True)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
