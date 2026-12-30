"""The file name and folder the user asked for, exactly as they said them.

"save the file in download as Test5.html" -> name "Test5.html", folder "downloads". Before this, names were lower-cased,
lost their dots and got a forced ``_flexie(HHMM)`` stamp.
"""
from __future__ import annotations

import os
import re

_QUOTED = r"[\"'“‘](?P<q>[^\"'“”‘’\n]{1,200})[\"'”’]"
_FOLDER_WORD = r"(?:downloads?|desktop|documents?|music|pictures?|videos?|[a-z]\s+drive|drive\s+[a-z]|[a-z]:)"
# "... in the downloads folder", "... on my desktop": where the name ends and the place starts
_PLACE = re.compile(rf"\s+(?:in|on|at|inside|into|to|under)\s+(?:the\s+|my\s+)?{_FOLDER_WORD}(?=$|[\s,.!?\\/])", re.I)
_LEAD = re.compile(r"\b(?:named|called|name\s+it|call\s+it|with\s+(?:the\s+)?(?:file\s*)?name|(?<!soon\s)(?<!well\s)as(?!\s+(?:soon|well)\b))\s+(?:it\s+)?", re.I)
_EXT_TAIL = re.compile(r"^(?P<n>.+?\.[A-Za-z0-9]{1,8})(?=$|[\s,;!?])")
_STOP = re.compile(r"\s+(?:in|on|at|inside|into|to|under|with|containing|about|for|and|then|that|which|using|from|please|but|"
                   r"if|replace|overwrite)\b.*$|[,;!?].*$", re.I)
# "create a file notes.txt", "save this to notes.txt" (no "named"): one token that ends in a real extension
KNOWN_EXTS = ("txt", "md", "html", "htm", "css", "js", "ts", "json", "py", "csv", "xml", "yaml", "yml", "log", "ini", "sql",
              "java", "cpp", "c", "bat", "ps1", "sh", "rtf", "svg", "pdf", "docx", "doc", "xlsx", "pptx", "tsv", "toml")
_BARE = re.compile(r"\b(?:file|document|doc|script|page|report|note|it|this|that|to|into|save|create|make|write)\s+"
                   rf"(?P<n>[\w()\-.]+\.(?:{'|'.join(KNOWN_EXTS)}))(?=$|[\s,;!?])", re.I)
# "save it as html" names a format, not a file
FORMATS = {"html": ".html", "web page": ".html", "webpage": ".html", "text": ".txt", "txt": ".txt", "markdown": ".md",
           "md": ".md", "json": ".json", "csv": ".csv", "python": ".py", "css": ".css", "javascript": ".js", "pdf": ".pdf",
           "word": ".docx", "docx": ".docx", "excel": ".xlsx", "xlsx": ".xlsx"}
_FORMAT = re.compile(r"^(?:an?\s+|the\s+)?(?P<f>" + "|".join(sorted(map(re.escape, FORMATS), key=len, reverse=True)) +
                     r")(?:\s+(?:file|document|doc|page|format))?$", re.I)
_NOT_NAMES = re.compile(r"^(?:an?\s+|the\s+|my\s+)?(?:file|document|doc|new\s+file|backup|copy|draft|it|this|that|is|usual|"
                        r"default|soon.*|well)$", re.I)

RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
# Real binary formats: plain text saved under these names is a damaged file.
BINARY_EXTS = {".pdf", ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".zip",
               ".mp3", ".mp4", ".wav", ".exe", ".dll", ".msi", ".scr", ".com", ".lnk"}
# Opening one of these runs it.
RUNS_WHEN_OPENED = {".bat", ".cmd", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".hta", ".py", ".pyw", ".reg",
                    ".sh", ".jar", ".msc", ".cpl"}


def _cut(rest: str) -> str:
    """The name at the start of ``rest`` (the words after "named" / "as")."""
    place = _PLACE.search(rest)
    head = rest[:place.start()] if place else rest
    m = _EXT_TAIL.match(head.strip())
    if m:
        return m.group("n").strip()
    return _STOP.sub("", " " + head.strip()).strip()


def wanted_name(text: str) -> tuple[str, str]:
    """(name, extension from a named format). Either may be "". The user's capitals are kept."""
    t = (text or "").strip()
    fmt = ""
    leads = list(_LEAD.finditer(t))
    for m in leads:
        rest = t[m.end():]
        q = re.match(_QUOTED, rest)
        name = q.group("q").strip() if q else _cut(rest)
        if not name:
            continue
        f = _FORMAT.match(name) if not q else None
        if f:
            fmt = fmt or FORMATS[f.group("f").lower()]
            continue
        if _NOT_NAMES.match(name):
            continue
        return name, fmt
    m = _BARE.search(t)
    return (m.group("n"), fmt) if m else ("", fmt)


def without_name(text: str, name: str) -> str:
    """``text`` with the file name taken out, so its words are not read as a topic or a folder."""
    return text.replace(name, " ", 1) if name else text


def safe_name(name: str) -> tuple[str, bool]:
    """(a name Windows accepts, whether it had to be changed)."""
    n = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", name or "")
    n = re.sub(r"\.{2,}", ".", n)
    n = n.strip().rstrip(". ")
    stem, ext = os.path.splitext(n)
    if stem.split(".")[0].strip().lower() in RESERVED:
        n = f"{stem}_file{ext}"
    if len(n) > 180:
        stem, ext = os.path.splitext(n)
        n = stem[:180 - len(ext)].rstrip(". ") + ext
    n = n if n.strip("-_. ") else "new_file"
    return n, n != (name or "")


_FOLDER_KEYS = {"download": "downloads", "document": "documents", "picture": "pictures", "video": "videos"}


def wanted_folder(text: str, known) -> str:
    """Key of the known folder the sentence points at ("in download" -> "downloads"), or ""."""
    t = (text or "").lower()
    words = sorted(set(known) | {k for k, v in _FOLDER_KEYS.items() if v in known}, key=len, reverse=True)
    if not words:
        return ""
    alt = "|".join(re.escape(w) for w in words)
    hits = list(re.finditer(rf"\b(?:in|on|at|inside|into|to|under)\s+(?:the\s+|my\s+)?(?P<k>{alt})\b", t))
    exact = "|".join(re.escape(w) for w in words if w in known)      # "a document about X" is not the Documents folder
    m = hits[-1] if hits else re.search(rf"\b(?P<k>{exact})\b", t)
    if not m:
        return ""
    k = m.group("k")
    return _FOLDER_KEYS.get(k, k) if k not in known else k


_REPLACE = re.compile(r"\b(?:replace|overwrite|over\s*write)\b(?!\s+\w+\s+with\b)", re.I)


def says_replace(text: str) -> bool:
    return bool(_REPLACE.search(text or "")) and not re.search(
        r"\b(?:don'?t|do\s+not|never|without)\s+(?:replac|over)", text or "", re.I)
