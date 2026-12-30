"""Typed tools for files, folders and apps, for the language model.

Before these the model had one door: write an English phrase that the keyword router understands. It kept calling sensible
tools that did not exist ("rename_file"), and for a request in another language it gave up. With typed arguments the meaning
arrives as data ({"old": "old.txt", "new": "new.txt"}), whatever words or language the user used.

Every change still goes through ``run_command``'s path, so the permission check, the confirmation, the injection rules and
undo are exactly the ones a spoken command gets.
"""
from __future__ import annotations

import os
import re

from core.agent.tools import Tool, ToolResult, _run_command

_FOLDERS = "downloads, desktop, documents, pictures, videos or music"
_MAX_READ = 6000


def _name(value: str) -> str:
    """One plain file name, or an absolute path. Line breaks and quotes can never smuggle in a second command."""
    v = re.sub(r"[\r\n\"“”]+", " ", str(value or "")).strip().strip("'")
    return v if re.match(r"^[a-zA-Z]:\\", v) else os.path.basename(v.replace("/", "\\").replace("\\", os.sep))


def _folder(value) -> str:
    from utils.config import Config
    from utils.file_names import wanted_folder
    return wanted_folder(f"in {value}", Config.FOLDER_SHORTCUTS) if value else ""


def _do(orch, command: str, args: dict) -> ToolResult:
    return _run_command(orch, {"command": command, "ask_first": args.get("ask_first") is True})


def _rename(orch, a: dict) -> ToolResult:
    old, new = _name(a["old"]), _name(a["new"])
    if not old or not new or re.search(r"\s(?:to|as)\s", old, re.I):
        return ToolResult(False, "give the old and the new file name", no_effect=True)
    return _do(orch, f"rename {old} to {new}", a)


def _delete(orch, a: dict) -> ToolResult:
    return _do(orch, f"delete the file {_name(a['name'])}", a)


def _new_folder(orch, a: dict) -> ToolResult:
    return _do(orch, f"create a folder named {_name(a['name'])} on {_folder(a.get('folder')) or 'desktop'}", a)


def _open_app(orch, a: dict) -> ToolResult:
    return _do(orch, f"open {_name(a['name'])}", a)


def _open_file(orch, a: dict) -> ToolResult:
    from utils import browsers
    name, folder, browser = _name(a["name"]), _folder(a.get("folder")), browsers.key(a.get("browser") or "")
    if a.get("browser") and not browser:
        return ToolResult(False, "browser must be edge, chrome, firefox, brave, opera or vivaldi", no_effect=True)
    if browser:
        from core.features import open_with
        ext = re.search(rf"\.(?:{open_with._EXTS})$", name, re.I)
        if not ext:                                           # "the test5 page": find the page that goes by that name
            hits = [p for p in orch.files._partial_matches(name.lower()) if p.lower().endswith((".html", ".htm", ".pdf"))]
            if len(hits) != 1:
                return ToolResult(False, "no single page or document has that name; give the full file name with its ending. "
                                  "Found: " + ", ".join(os.path.basename(h) for h in hits[:5]), no_effect=True)
            name = os.path.basename(hits[0])
        return _do(orch, f"open {name}{f' from {folder}' if folder else ''} in {browser}", a)
    return _do(orch, f"open {name}{f' in {folder}' if folder else ''}", a)


def _find(orch, name: str, folder: str) -> tuple[str, list[str]]:
    from utils.config import Config
    if os.path.isabs(name):
        return (name, []) if os.path.isfile(name) else ("", [])
    if folder and os.path.isfile(os.path.join(Config.FOLDER_SHORTCUTS[folder], name)):
        return os.path.join(Config.FOLDER_SHORTCUTS[folder], name), []
    path, cands = orch.files.resolve_item(name)
    return (path or "") if path and os.path.isfile(path) else "", list(cands or [])


def _read(orch, a: dict) -> ToolResult:
    from core.security.file_policy import PolicyDenied, check_read
    path, cands = _find(orch, _name(a["name"]), _folder(a.get("folder")))
    if not path:
        return ToolResult(False, "file not found" + (". Similar: " + ", ".join(map(os.path.basename, cands[:5])) if cands else ""),
                          no_effect=True)
    try:
        path = check_read(path)
        if path.lower().endswith(".pdf"):
            from pypdf import PdfReader
            text = "\n".join((p.extract_text() or "") for p in PdfReader(path).pages[:20])
        else:
            with open(path, "rb") as f:
                raw = f.read(_MAX_READ * 4)
            if b"\0" in raw[:2000]:
                return ToolResult(False, "that is not a text file", no_effect=True)
            text = raw.decode("utf-8", errors="replace")
    except PolicyDenied as e:
        return ToolResult(False, f"not allowed: {e}", no_effect=True)
    except Exception as e:  # noqa: BLE001 - damaged PDF, locked file...
        return ToolResult(False, f"could not read it: {type(e).__name__}", no_effect=True)
    return ToolResult(True, f"{os.path.basename(path)}:\n{text[:_MAX_READ]}" + (" ...(cut)" if len(text) > _MAX_READ else ""))


def _save(orch, a: dict) -> ToolResult:
    name, folder = _name(a["name"]), _folder(a.get("folder")) or "desktop"
    if not name:
        return ToolResult(False, "give a file name", no_effect=True)
    if a.get("ask_first") is True:
        return ToolResult(False, "saving never overwrites; tell the user the name and content with {\"ask\": ...} first",
                          no_effect=True)
    content = str(a.get("content") or "")
    last = getattr(getattr(orch, "ctx", None), "last_response", None)
    if not content.strip():
        if not isinstance(last, str) or not last.strip():
            return ToolResult(False, "nothing to save: pass the text as content", no_effect=True)
        content = last
    from core.handlers.files import _ask_replace_or_keep
    said = orch.files.create_document(f'save this as "{name}" in {folder}', content, on_exists=_ask_replace_or_keep(orch))
    path = getattr(orch.files, "last_created_path", None)
    if not path:
        return ToolResult(False, said, no_effect=True)
    orch.ctx.update(active_document=path, last_path=path)
    return ToolResult(True, said)


def tools() -> list[Tool]:
    s, b = "string", "boolean"
    name, folder = {"type": s, "required": True}, {"type": s}
    first = {"ask_first": {"type": b}}
    return [
        Tool("open_app", "Open an installed app by its English name (notepad, calculator, spotify).", {"name": name}, _open_app,
             "command"),
        Tool("open_file", f"Open a file of the user. folder: {_FOLDERS}. browser: only when the user names one (edge, chrome, "
             "firefox).", {"name": name, "folder": folder, "browser": folder}, _open_file, "command"),
        Tool("read_file", "Read a text, csv, html or pdf file of the user, to answer about it or use its content.",
             {"name": name, "folder": folder}, _read, "read"),
        Tool("save_file", "Save text under exactly this name. Leave content out to save the last answer. Never overwrites "
             "without asking.", {"name": name, "folder": folder, "content": folder}, _save, "write"),
        Tool("rename_file", "Rename a file or folder. ask_first=true when the user, in any words, wants to see or approve it "
             "before it happens.", {"old": name, "new": name, **first}, _rename, "command"),
        Tool("delete_file", "Move one file to the Recycle Bin; Flexie asks the user itself.", {"name": name}, _delete, "command"),
        Tool("create_folder", "Make an empty folder.", {"name": name, "folder": folder, **first}, _new_folder, "command"),
    ]
