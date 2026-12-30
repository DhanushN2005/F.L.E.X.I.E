"""A clean, self-contained HTML page from simple marked-up text. Everything is escaped: web text can never become a script."""
from __future__ import annotations

import html
import re

_CSS = """:root{color-scheme:light dark;--bg:#f7f6f2;--card:#fff;--ink:#1d2433;--soft:#5b6475;--line:#e3e0d8;--accent:#0b6e6e}
@media(prefers-color-scheme:dark){:root{--bg:#14171d;--card:#1c2028;--ink:#e9ebf0;--soft:#a3abba;--line:#2d333f;--accent:#5cc8c0}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:17px/1.65 "Segoe UI",system-ui,sans-serif}
main{max-width:780px;margin:0 auto;padding:48px 24px 72px}h1{font-size:2.1rem;line-height:1.2;margin:0 0 .3em}
h2{font-size:1.35rem;margin:2em 0 .5em;padding-top:1em;border-top:1px solid var(--line)}h3{font-size:1.1rem;margin:1.5em 0 .3em}
.date{color:var(--soft);margin:0 0 2em}a{color:var(--accent);overflow-wrap:anywhere}li{margin:.35em 0}
table{border-collapse:collapse;width:100%;margin:1em 0;display:block;overflow-x:auto}th,td{border:1px solid var(--line);padding:.5em .75em;text-align:left}
th{background:var(--card)}code{background:var(--card);border:1px solid var(--line);padding:.1em .35em;border-radius:4px}
.sources{font-size:.92rem;color:var(--soft)}"""


def _inline(text: str) -> str:
    t = html.escape(text, quote=True)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^\s)]+)\)", r'<a href="\2" rel="noopener noreferrer">\1</a>', t)
    t = re.sub(r'(?<!["=>/\w])(https?://[^\s<]+[^\s<.,;:)])', r'<a href="\1" rel="noopener noreferrer">\1</a>', t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])", r"<em>\1</em>", t)
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", t)


def body(text: str) -> str:
    out: list[str] = []
    kind = ""                                                   # the open list: "ul" | "ol" | ""

    def end():
        nonlocal kind
        if kind:
            out.append(f"</{kind}>")
            kind = ""
    lines = (text or "").replace("\r\n", "\n").split("\n")
    para: list[str] = []

    def flush():
        if para:
            out.append("<p>" + _inline(" ".join(para)) + "</p>")
            para.clear()
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        head = re.match(r"(#{1,4})\s+(.+)", line)
        item = re.match(r"(?:[-*\u2022]|(\d+)[.)])\s+(.+)", line)
        if line.startswith("|") and i + 1 < len(lines) and re.fullmatch(r"\s*\|?[\s:|-]+\|?\s*", lines[i + 1]) and "-" in lines[i + 1]:
            flush()
            end()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            out.append("<table><tr>" + "".join(f"<th>{_inline(c)}</th>" for c in rows[0]) + "</tr>" + "".join(
                "<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>" for r in rows[2:]) + "</table>")
            continue
        if not line or head or item:
            flush()
        if head:
            end()
            n = min(3, max(2, len(head[1])))
            out.append(f"<h{n}>{_inline(head[2].strip('# '))}</h{n}>")
        elif item:
            want = "ol" if item[1] else "ul"
            if kind != want:
                end()
                kind = want
                out.append(f"<{want}>")
            out.append(f"<li>{_inline(item[2])}</li>")
        elif line and not re.fullmatch(r"[-*_]{3,}", line):
            end()
            para.append(line)
        i += 1
    flush()
    end()
    return "\n".join(out)


def page(title: str, text: str, sources: list[dict] | None = None, date: str = "") -> str:
    title = (title or "Report").strip()
    text = re.sub(rf"^\s*#\s+{re.escape(title)}\s*\n", "", text or "", flags=re.I)          # the title is shown once
    src = ""
    seen: set[str] = set()
    rows = [s for s in (sources or []) if re.match(r"https?://", s.get("url", "")) and not (s["url"] in seen or seen.add(s["url"]))]
    if rows:
        src = '<h2>Sources</h2>\n<ol class="sources">' + "".join(
            f'<li><a href="{html.escape(s["url"], quote=True)}" rel="noopener noreferrer">{html.escape(s.get("title") or s["url"])}</a></li>'
            for s in rows) + "</ol>"
    day = f'<p class="date">{html.escape(date)}</p>' if date else ""
    return (f'<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n<meta name="viewport" content="width=device-width, '
            f'initial-scale=1">\n<title>{html.escape(title)}</title>\n<style>{_CSS}</style>\n</head>\n<body>\n<main>\n'
            f"<h1>{html.escape(title)}</h1>\n{day}\n{body(text)}\n{src}\n</main>\n</body>\n</html>\n")
