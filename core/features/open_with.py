"""Open a local file in the browser the user names: "open test5.html in edge", "show the report.pdf from downloads in chrome",
"open the html in firefox" (the page made last). It used to become a web search for the file name.
"""
from __future__ import annotations

import os
import re

from core.feature_registry import register
from utils import browsers

# Pages, pictures and text a browser can show. Never programs or scripts.
_EXTS = "html?|xhtml|mht|mhtml|pdf|svg|png|jpe?g|gif|webp|bmp|ico|txt|md|json|xml|csv|log|css|mp4|webm|mp3|wav"
_VERB = r"(?:open|show|view|launch|display|run|load|opn|ope)"
_FROM = (r"(?:\s+(?:file|page|document|report))?(?:\s+(?:in|on|from|inside)\s+(?:the\s+|my\s+)?"
         r"(?P<folder>downloads?|desktop|documents?|pictures?|videos?|music)(?:\s+folder)?)?")
_IN = rf"\s+(?:in|on|with|using|via|through)\s+(?:the\s+|my\s+)?(?P<browser>{browsers.NAMES})(?:\s+browser)?"
_END = r"(?:\s+(?:please|now|for\s+me))*\s*[.!?]*\s*$"
_HEAD = rf"^\s*(?:please\s+|can\s+you\s+|could\s+you\s+)*{_VERB}\s+(?:up\s+)?(?:the\s+|my\s+|that\s+)?(?:local\s+)?(?:file\s+|page\s+)?"
_NAMED = re.compile(_HEAD + rf"[\"']?(?P<name>(?!https?:)[^\"'/|<>*?]{{1,150}}?\.(?:{_EXTS}))[\"']?" + _FROM + _IN + _END, re.I)
_LAST = re.compile(_HEAD + r"(?P<kind>html|htnl|web\s*page|page|report|pdf|file|document)"
                   r"(?:\s+(?:that\s+)?(?:you|i|we)\s+(?:have\s+)?(?:just\s+)?(?:made|created|saved|wrote|generated|built))?" + _FROM + _IN + _END, re.I)
_KIND_EXTS = {"html": (".html", ".htm"), "htnl": (".html", ".htm"), "page": (".html", ".htm"), "webpage": (".html", ".htm"),
              "pdf": (".pdf",)}
_PATH = re.compile(_HEAD + rf"[\"']?(?P<name>[a-z]:\\[^\"'|<>*?]{{1,250}}?\.(?:{_EXTS}))[\"']?" + _FROM + _IN + _END, re.I)


def _recent(orch, kind: str) -> str:
    """The file made or opened last that fits "the html", "the report"..."""
    allowed = _KIND_EXTS.get(re.sub(r"\s+", "", kind.lower()))
    files, ctx = getattr(orch, "files", None), getattr(orch, "ctx", None)
    for p in (getattr(files, "last_created_path", None), getattr(ctx, "active_document", None),
              getattr(files, "last_opened_path", None), getattr(ctx, "last_path", None)):
        if isinstance(p, str) and os.path.isfile(p) and re.search(rf"\.(?:{_EXTS})$", p, re.I) \
                and (not allowed or p.lower().endswith(allowed)):
            return p
    return ""


def _find(orch, name: str, folder: str) -> tuple[str, list[str]]:
    from utils.config import Config
    if os.path.isabs(name):
        return (name, []) if os.path.isfile(name) else ("", [])
    if folder:
        from utils.file_names import wanted_folder
        base = Config.FOLDER_SHORTCUTS.get(wanted_folder(f"in {folder}", Config.FOLDER_SHORTCUTS), "")
        p = os.path.join(base, name) if base else ""
        return (p, []) if p and os.path.isfile(p) else ("", [])
    made = getattr(orch.files, "last_created_path", None)
    if isinstance(made, str) and os.path.basename(made).lower() == name.lower() and os.path.isfile(made):
        return made, []
    path, cands = orch.files.resolve_item(name, exact_only=True)
    if path and os.path.isfile(path) and os.path.basename(path).lower() == name.lower():
        return path, []
    return "", [c for c in cands if os.path.basename(c).lower() == name.lower() and os.path.isfile(c)]


def handle(orch, command: str) -> bool:
    m = _PATH.match(command) or _NAMED.match(command)
    last = None if m else _LAST.match(command)
    if not m and not last:
        return False
    hit = m or last
    browser, folder = browsers.key(hit.group("browser")), (hit.group("folder") or "")
    if m:
        name = m.group("name").strip()
        path, cands = _find(orch, name, folder)
        if not path and cands:
            from core.handlers.files import _choose_candidate
            path = _choose_candidate(orch, cands) or ""
            if not path:
                orch.speak("Okay, I did not open anything.")
                return True
        if not path:
            where = f" in {folder.capitalize()}" if folder else " on this PC"
            orch.speak(f"I couldn't find {name}{where}, so I opened nothing.")
            return True
    else:
        path = _recent(orch, last.group("kind"))
        if not path:
            orch.speak(f"Which {last.group('kind')} do you mean? Say its file name, like: open test.html in {browser}.")
            return True
    from core.security.file_policy import denied_reason
    why = denied_reason(os.path.realpath(path), "read")
    if why:
        orch.speak(f"I can't open that one ({why}).")
        return True
    label, base = browsers.LABEL[browser], os.path.basename(path)
    if browsers.open_file(path, browser):
        orch.files.last_opened_path = path
        orch.ctx.update(active_document=path, last_path=path)
        orch.speak(f"Opening {base} in {label}.")
        return True
    voice = getattr(orch, "voice", None)
    if voice is not None and voice.confirm(f"{label} isn't available on this PC. Open {base} in your default app instead?"):
        orch.speak(orch.files.open_path(path))
    else:
        orch.speak(f"{label} isn't available, so I left {base} closed.")
    return True


# A website or a search in a browser that is not Flexie's own Chrome: "open youtube.com in edge", "search for cats in firefox".
_OTHER = r"(?P<browser>(?:microsoft\s+|ms\s+|mozilla\s+)?(?:edge|firefox|brave|opera|vivaldi))(?:\s+browser)?"
_VIA = r"\s+(?:in|on|with|using|via|through)\s+(?:the\s+|my\s+)?"
_LEAD = r"^\s*(?:please\s+|can\s+you\s+|could\s+you\s+)*"
_SITE = re.compile(_LEAD + r"(?:open|go\s+to|visit|load|show|browse\s+to|navigate\s+to)\s+(?:up\s+)?(?:the\s+)?(?:website\s+|site\s+)?"
                   r"(?P<url>https?://\S+|(?:[a-z0-9-]+\.)+[a-z]{2,}(?::\d+)?(?:/\S*)?)" + _VIA + _OTHER + _END, re.I)
_SEARCH = re.compile(_LEAD + r"(?:search|google|look\s+up)\s+(?:the\s+web\s+)?(?:for\s+)?(?P<query>\S.{0,250}?)" + _VIA + _OTHER + _END, re.I)


def handle_web(orch, command: str) -> bool:
    m = _SITE.match(command)
    s = None if m else _SEARCH.match(command)
    if not m and not s:
        return False
    if m:
        url = m.group("url")
        url = url if re.match(r"https?://", url, re.I) else "https://" + url
        what = re.sub(r"^https?://", "", url, flags=re.I)
    else:
        from urllib.parse import quote_plus
        what = s.group("query").strip()
        url = "https://www.google.com/search?q=" + quote_plus(what)
    from core.security.ssrf import guard
    ok, why = guard(url)
    if not ok:
        orch.speak(f"I didn't open that address: {why}.")
        return True
    label = browsers.LABEL[browsers.key((m or s).group("browser"))]
    if browsers.open_url(url, label):
        orch.ctx.update(url=url)
        orch.speak(f"Opening {what} in {label}." if m else f"Searching for {what} in {label}.")
    else:
        orch.speak(f"{label} isn't available on this PC, so I opened nothing. Say it again without the browser to use Chrome.")
    return True


register("web_open_with", handle_web, patterns=[(_SITE, 0.98), (_SEARCH, 0.995)],
         summary="open a website or search the web in the browser the user names: Edge, Firefox, Brave, Opera, Vivaldi",
         effect="write", online=True, example="open youtube.com in edge")
register("file_open_with", handle, patterns=[(_PATH, 0.99), (_NAMED, 0.99), (_LAST, 0.97)],
         summary="open a local file (html, pdf, picture, text) in the browser the user names: Edge, Chrome, Firefox, Brave",
         effect="write", online=False, example="open test5.html in edge")
