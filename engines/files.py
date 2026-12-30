import difflib
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser

from utils.config import Config
from utils.helpers import find_executable
from utils.name_index import get_shared_index

_LEADING_WORDS = {"delete", "remove", "erase", "trash", "the", "file", "folder", "please", "rename", "directory", "named",
                  "called"}
_OWNER_WORDS = {"my", "this"}          # dropped only before file/folder: "delete my file x" but keep "My Report.docx"
_TRAILING_WORDS = {"file", "folder", "directory"}


def clean_target(query: str) -> str:
    """Strip only LEADING verb/article/'file'/'folder' tokens; preserve case and the rest."""
    toks = query.strip().split()
    while toks and (toks[0].lower() in _LEADING_WORDS
                    or (toks[0].lower() in _OWNER_WORDS and len(toks) > 1 and toks[1].lower() in _TRAILING_WORDS)):
        toks.pop(0)
    while len(toks) > 1 and toks[-1].lower() in _TRAILING_WORDS:      # "the report.pdf file" -> report.pdf
        toks.pop()
    return " ".join(toks).strip().strip("'\"")


class RecycleBinError(RuntimeError):
    """The Recycle Bin call failed; nothing was deleted."""


class FileManager:
    def __init__(self):
        self._cache: dict[str, str] = {}
        self._cache_lock = threading.Lock()
        self.last_candidates: list[str] = []
        self.last_opened_path = None
        self.last_created_path = None
        self.last_rename = None
        self._index_obj = get_shared_index()
        self._index_obj.refresh_async()

    # ---- thread-safe, validated cache (EN-2)
    def _cache_get(self, key: str):
        with self._cache_lock:
            path = self._cache.get(key)
        if path is None:
            return None
        if os.path.exists(path) or path.startswith("http"):
            return path
        with self._cache_lock:
            self._cache.pop(key, None)
        return None

    def _cache_set(self, key: str, path: str) -> None:
        with self._cache_lock:
            self._cache[key] = path

    @property
    def _all_names(self) -> list[str]:
        return list(set(Config.FOLDER_SHORTCUTS) | set(Config.APPS) | self._index_obj.names())

    def _suggest(self, q, n=3):
        return difflib.get_close_matches(q.lower(), self._all_names, n=n, cutoff=0.4)

    def _launch_path(self, path: str, is_run: bool = False):
        """Helper to run or open a file/application path safely."""
        if not path or not os.path.exists(path):
            raise FileNotFoundError(f"Path does not exist: {path}")
        if is_run and path.lower().endswith((".exe", ".bat", ".cmd", ".ps1")):
            subprocess.Popen([path], shell=False)
        elif is_run and path.lower().endswith(".py"):
            subprocess.Popen([sys.executable or "python", path], shell=False)
        else:
            os.startfile(path)

    def open_path(self, path: str) -> str:
        """Open exactly this (already chosen) path."""
        try:
            self._launch_path(path)
            self.last_opened_path = path
            return f"Opened {os.path.basename(path)}."
        except Exception as e:
            return f"I couldn't open it: {e}"

    def open_item(self, query: str, target_path: str = None) -> str:
        is_run = "run" in query.lower()
        q = re.sub(r"\b(open|run|launch|start|the|folder|app|application)\b", "", query).strip().lower()
        if not q:
            return "I heard you say open, but I didn't catch what you want me to open. Could you repeat that?"

        self.last_candidates = []
        cached = self._cache_get(q)
        if cached:
            try:
                if target_path:
                    subprocess.Popen([cached, target_path])
                else:
                    os.startfile(cached)
                return f"Opening {q}."
            except Exception as _e:
                logging.debug("cached open failed: %s", _e)
                with self._cache_lock:
                    self._cache.pop(q, None)

        # Check if q corresponds to a directory or project on desktop or search roots
        clean_q = re.sub(r"\b(created|my|the|new|project)\b", "", q).strip()
        desktop = Config.FOLDER_SHORTCUTS.get("desktop", "")
        if desktop and os.path.isdir(desktop):
            for entry in os.listdir(desktop):
                entry_path = os.path.join(desktop, entry)
                if os.path.isdir(entry_path):
                    entry_clean = entry.lower().replace("_", "").replace(" ", "").replace("-", "")
                    q_clean = clean_q.replace("_", "").replace(" ", "").replace("-", "")
                    if q_clean == entry_clean or (q_clean and q not in Config.APPS and (        # "open notepad" is the app
                            q_clean in entry_clean or (len(entry_clean) > 2 and entry_clean in q_clean))):
                        try:
                            if target_path:
                                self._launch_path(entry_path, is_run)
                            else:
                                os.startfile(entry_path)
                            self._cache_set(q, entry_path)
                            self.last_opened_path = entry_path
                            return f"Opening project folder {entry}."
                        except Exception as _e:
                            logging.debug("Could not open desktop folder %s: %s", entry, _e)

        # App lookup (exact match first, then whole-word match)
        for app, path in Config.APPS.items():
            if re.search(r"\b" + re.escape(app) + r"\b", q):
                try:
                    if path.startswith("http"):
                        webbrowser.open(path)
                    else:
                        # Try to resolve path dynamically if it's an app
                        resolved_path = find_executable(app, path)
                        if os.path.exists(resolved_path):
                            if target_path:
                                subprocess.Popen([resolved_path, target_path])
                            else:
                                os.startfile(resolved_path)
                            self._cache_set(q, resolved_path)
                        else:
                            # Use os.startfile instead of shell for safety
                            try:
                                if target_path and os.path.exists(target_path):
                                    os.startfile(target_path)
                                else:
                                    os.startfile(path)
                            except Exception as _e:
                                logging.debug("[engines/files.py:73] Swallowed exception: %s: %s", type(_e).__name__, _e)
                                # Fail closed: 'start' is a cmd.exe builtin and
                                # would need a shell to run — do not shell out.
                                return f"Error opening {app}: {type(_e).__name__}"
                            self._cache_set(q, path)
                    return f"Opening {app}."
                except Exception as e:
                    logging.debug("[engines/files.py:79] Swallowed exception: %s: %s", type(e).__name__, e)
                    return f"Error opening {app}: {e}"

        file_tokens = [token for token in q.split() if "." in token and not token.endswith(".")]
        file_name = max(file_tokens, key=len) if file_tokens else None
        if file_name:
            for folder_name, folder_path in Config.FOLDER_SHORTCUTS.items():
                if folder_name in q and os.path.isdir(folder_path):
                    candidate = os.path.join(folder_path, file_name)
                    if os.path.isfile(candidate):
                        try:
                            self._launch_path(candidate, is_run)
                            self._cache_set(q, candidate)
                            self.last_opened_path = candidate
                            return f"{'Ran' if is_run else 'Found and opened'} {os.path.basename(candidate)}."
                        except Exception as e:
                            logging.debug("[engines/files.py:87] Swallowed exception: %s: %s", type(e).__name__, e)
                            return f"I found it, but couldn't open it: {e}"

            path = self._find_item_path(q)
            if not path and not self.last_candidates:
                path = self._find_item_path(file_name)
            if path:
                try:
                    self._launch_path(path, is_run)
                    self._cache_set(q, path)
                    self.last_opened_path = path
                    return f"{'Ran' if is_run else 'Found and opened'} {os.path.basename(path)}."
                except Exception as e:
                    logging.debug("[engines/files.py:104] Swallowed exception: %s: %s", type(e).__name__, e)
                    return f"I found it, but couldn't open it: {e}"
            if self.last_candidates:
                return self._ambiguous_reply(self.last_candidates)
            return f"I couldn't find '{file_name}' on your system."

        # Folder lookup
        for name, path in Config.FOLDER_SHORTCUTS.items():
            if name in q and os.path.exists(path):
                os.startfile(path)
                self._cache_set(q, path)
                return f"Opening {name}."

        # Stop-words and length guards for fuzzy/deep lookups
        words = q.split()
        stop_words = {"my", "the", "a", "an", "on", "off", "of", "to", "in", "at", "for", "with", "app", "folder", "file", "device"}
        filtered_words = [w for w in words if w not in stop_words]

        # If all words are stop words, or the query itself is a stop word, completely block fuzzy/deep search
        if not filtered_words or q in stop_words:
            return f"I couldn't find '{q}' on your system."

        keyword = filtered_words[-1]

        # Enforce length >= 4 and strict stop-word filters to block incorrect activations (such as opening CrossDevice for "of")
        if len(keyword) < 4 or keyword in stop_words:
            return f"I couldn't find '{q}' on your system. Please be more specific."

        # Folder/File deep lookup (new robust method)
        path = self._find_item_path(q)
        if not path and not self.last_candidates:
            path = self._find_item_path(keyword)

        if path:
            try:
                self._launch_path(path, is_run)
                self._cache_set(q, path)
                self.last_opened_path = path
                verb = "Ran" if is_run else "Found and opened"
                return f"{verb} {os.path.basename(path)}."
            except Exception as e:
                logging.debug("[engines/files.py:115] Swallowed exception: %s: %s", type(e).__name__, e)
                self.last_opened_path = None
                return f"I found it, but couldn't open it: {e}"

        if self.last_candidates:
            return self._ambiguous_reply(self.last_candidates)

        # Fuzzy suggestion (only for safe keywords)
        sugg = self._suggest(keyword)
        if sugg:
            return f"NOT_FOUND:{q}|{','.join(sugg)}"
        return f"I couldn't find '{q}' anywhere on your system."

    def create_folder(self, cmd: str) -> str:
        loc = Config.FOLDER_SHORTCUTS.get("desktop", Config.USER_HOME)
        cmd_lower = cmd.lower()
        # a place said with in / on / at wins; a bare word counts only outside the name ("a folder called music" is no place)
        unnamed = re.split(r"\b(?:named|called)\b", cmd_lower)[0]
        for said in (r"\b(?:in|on|at|inside)\s+(?:the\s+|my\s+)?{}\b", r"\b{}\b"):
            hit = next((p for n, p in Config.FOLDER_SHORTCUTS.items()
                        if re.search(said.format(re.escape(n)), cmd_lower if "in|on" in said else unnamed)), None)
            if hit:
                loc = hit
                break

        # Dynamic Drive Detection (e.g., 'e drive', 'drive e', or 'e:\')
        drive_match = re.search(r"\b(?:([a-zA-Z])\s+drive|drive\s+([a-zA-Z]))\b", cmd, re.IGNORECASE)
        if drive_match:
            drive_let = drive_match.group(1) or drive_match.group(2)
            loc = f"{drive_let.upper()}:\\"
        else:
            drive_match2 = re.search(r"\b([a-zA-Z]):\\", cmd, re.IGNORECASE)
            if drive_match2:
                loc = f"{drive_match2.group(1).upper()}:\\"

        # Absolute path provided directly
        absolute_match = re.search(r"([a-zA-Z]:\\[^\s]+)", cmd)
        if absolute_match:
            return self._create_absolute(absolute_match.group(1))
        name = "Flexie_Folder"
        if "named" in cmd:
            name = cmd.split("named")[-1].strip()
        elif "called" in cmd:
            name = cmd.split("called")[-1].strip()
        else:
            # Try to extract name from command if user says "create a folder in desktop notes" or "create folder test"
            rem = re.sub(r"\b(create|make|new|a|the|folder|directory|in|on|at|inside|desktop|downloads|documents)\b", "", cmd, flags=re.IGNORECASE).strip()
            if rem:
                name = rem.split()[0].strip()

        # Clean up name: stop at prepositions (e.g., "dhanush on desktop" -> "dhanush")
        for stop in [" on ", " at ", " in ", " inside "]:
            if stop in f" {name} ":
                name = name.split(stop.strip())[0].strip()
        name = re.sub(r'[\\/*?:"<>|]', "", name).strip() or "Flexie_Folder"
        path = os.path.join(loc, name)

        # Priority 1 & 6: Execute with focus and verification loop
        retries = 2
        for attempt in range(retries):
            try:
                os.makedirs(path, exist_ok=True)
                # Verification: verify folder exists on system
                if os.path.isdir(path):
                    return path
            except Exception as e:
                logging.debug("[engines/files.py:167] Swallowed exception: %s: %s", type(e).__name__, e)
                if attempt == retries - 1:
                    raise e
                time.sleep(0.2)
        return path # Return path for context chaining

    def _create_absolute(self, path: str) -> str:
        import time

        from utils.path_jail import is_system_location
        if is_system_location(path):
            raise ValueError(f"Refusing to create system location: {path}")
        retries = 2
        for attempt in range(retries):
            try:
                os.makedirs(path, exist_ok=True)
                if os.path.isdir(path):
                    return path
            except Exception as e:
                logging.debug("[engines/files.py:181] Swallowed exception: %s: %s", type(e).__name__, e)
                if attempt == retries - 1:
                    raise e
                time.sleep(0.2)
        return path

    def create_document(self, cmd: str, content: str = "", target_dir: str = None, on_exists=None) -> str:
        """Create a text document with exactly the name and in the folder the user said.

        ``on_exists(path)`` answers "replace", "keep" or "cancel" when the name is taken; without it both are kept.
        A replaced file is copied to Flexie's backup folder first.
        """
        from core.security.file_policy import denied_reason
        from utils import file_names
        self.last_created_path = None
        wanted, fmt = file_names.wanted_name(cmd)
        place = file_names.without_name(cmd, wanted)          # "music ideas.txt on desktop" goes to the desktop
        loc = target_dir or Config.FOLDER_SHORTCUTS.get("desktop", Config.USER_HOME)

        # 1. Where
        named = file_names.wanted_folder(place, Config.FOLDER_SHORTCUTS)
        if named:
            loc = Config.FOLDER_SHORTCUTS[named]
        drive = re.search(r"\b(?:([a-zA-Z])\s+drive|drive\s+([a-zA-Z]))\b", place, re.IGNORECASE)
        if drive:
            loc = f"{(drive.group(1) or drive.group(2)).upper()}:\\"
        absolute = re.search(r"([a-zA-Z]:\\[^\"<>|?*\n]*)", cmd)
        if absolute:
            full = absolute.group(1).strip().rstrip("'.,;")
            tail = re.match(r"(.+\\)([^\\]*?\.[A-Za-z0-9]{1,10})(?=$|\s)", full)
            if tail:                                          # "C:\\work\\a.txt" names the file too
                loc, wanted = tail.group(1), tail.group(2)
            else:
                loc = full.split(" ")[0] if not os.path.isdir(full) else full
        loc = os.path.abspath(loc)

        # 2. Which kind of file
        words = place.lower()
        ext = fmt or ".txt"
        if not fmt:
            for found, pattern in ((".html", r"\bhtml\b|\bweb\s*page|\b(?:landing|login|home)\s*page|\bwebsite\b"),
                                   (".css", r"\bcss\b|\bstyle\s*sheet"), (".py", r"\bpython\b|\bpy\s+(?:file|script)\b"),
                                   (".js", r"\bjavascript\b|\bjs\s+file\b"), (".json", r"\bjson\b"),
                                   (".md", r"\bmarkdown\b|\bmd\b|\breadme\b")):
                if re.search(pattern, words):
                    ext = found
                    break

        # 3. What it is called
        notes = []
        if wanted:
            name, changed = file_names.safe_name(wanted)
            if changed:
                notes.append(f"Windows does not allow the name '{wanted}'")
        else:
            topic = re.search(r"\babout\s+(.+)$", words) or (re.search(r"\bfor\s+(.+)$", words) if ext == ".py" else None)
            text = re.sub(r"\s+(?:in|on|at|inside|to)\s+(?:the\s+|my\s+)?(?:downloads?|desktop|documents?)\b.*$", "",
                          topic.group(1)) if topic else ""
            name = re.sub(r"[^\w\s-]", "", text).strip().replace(" ", "_")[:80] or "new_file"
        has_ext = os.path.splitext(name)[1].lower()
        if not re.fullmatch(r"\.[a-z][a-z0-9]{0,7}", has_ext) and not re.fullmatch(r"\.[a-z]\w*", name, re.I):
            name += ext
            has_ext = ext
        if has_ext in file_names.BINARY_EXTS:                 # plain text under .pdf / .docx is a file no app can open
            name = os.path.splitext(name)[0] + ".txt"
            notes.append(f"I can only write text here, not a real {has_ext} file")
        path = os.path.join(loc, name)
        why = denied_reason(os.path.realpath(path), "write")
        if why:
            return f"I did not create {name}: that is a protected place or name ({why})."
        try:
            os.makedirs(loc, exist_ok=True)
        except OSError as e:
            return f"I did not create {name}: I can't use the folder {loc} ({e.strerror or e})."

        # 4. The name is taken
        backup = ""
        if os.path.exists(path):
            if os.path.isfile(path) and self._same_text(path, content):
                self.last_created_path = path
                return f"{name} is already in {os.path.basename(loc) or loc} with exactly this content, so I kept it."
            choice = "replace" if file_names.says_replace(place) else (on_exists(path) if on_exists else "keep")
            if choice == "cancel":
                return f"Okay, I left {name} as it was and saved nothing."
            if choice == "replace" and os.path.isfile(path):
                backup = self._backup(path)
                if not backup:                                # no backup, no overwrite
                    notes.append(f"I could not back up the old {name}, so I kept both")
            if not backup:
                path = self._unique_path(path)
        name = os.path.basename(path)

        # Priority 1: Execution verification and self-healing loop
        success = False
        err_msg = ""
        for _ in range(2):
            try:
                # written beside the target and moved over it, so a failure never leaves half a file
                tmp = f"{path}.flexie-tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(content)
                os.replace(tmp, path)
                if self._same_text(path, content):            # read back: this is what "created" means
                    success = True
                    break
            except Exception as write_err:
                logging.debug("[engines/files.py:258] Swallowed exception: %s: %s", type(write_err).__name__, write_err)
                err_msg = str(write_err)
                try:
                    os.remove(f"{path}.flexie-tmp")
                except OSError:
                    pass
                time.sleep(0.3)

        if success:
            # Update cache/context
            self._cache_set(name.lower(), path)
            self.last_created_path = path

            # Show the new document. A script is opened for editing: "opening" a .bat or .js would RUN it.
            try:
                if os.path.splitext(path)[1].lower() in file_names.RUNS_WHEN_OPENED:
                    os.startfile(path, "edit")
                else:
                    os.startfile(path)
            except Exception as open_err:
                logging.debug("[engines/files.py:270] Swallowed exception: %s: %s", type(open_err).__name__, open_err)
                pass

            said = f"Created document '{name}' at {os.path.basename(loc) or loc}."
            if backup:
                said = f"Replaced '{name}' at {os.path.basename(loc) or loc}. The old one is saved at {backup}."
            return said + "".join(f" {n[0].upper()}{n[1:]}, so the name is '{name}'." if "allow" in n or "real" in n
                                  else f" {n}." for n in notes)
        else:
            # Priority 6: Recovery self-healing clipboard fallback
            self.last_created_path = None
            try:
                import pyperclip
                pyperclip.copy(content)
                return f"Verification Alert: Failed to write file due to permissions or disk error. However, self-healing has saved the content to your clipboard. You can press Ctrl+V to paste it manually. Details: {err_msg}"
            except Exception as _e:
                logging.debug("[engines/files.py:281] Swallowed exception: %s: %s", type(_e).__name__, _e)
                return f"Failed to create document: {err_msg}"

    def find_files(self, name: str) -> list[str]:
        """Return up to 5 files whose name contains ``name`` (uses the shared bounded index)."""
        return [p for p in self._index_obj.partial(name, limit=25) if os.path.isfile(p)][:5]



    # ------------------------------------------------------------------ organize (EN-21)
    def _undo_log_path(self) -> str:
        from utils.paths import data_file
        return data_file("organize_undo.json")

    def organize_desktop(self) -> str:
        desk = Config.FOLDER_SHORTCUTS["desktop"]
        cats = {
            "Images": {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".svg"},
            "Documents": {".pdf", ".docx", ".doc", ".txt", ".pptx", ".xlsx"},
            "Videos": {".mp4", ".mkv", ".avi", ".mov"},
            "Music": {".mp3", ".wav", ".flac"},
            "Code": {".py", ".js", ".ts", ".html", ".css", ".java", ".cpp"},
            "Archives": {".zip", ".rar", ".7z", ".tar", ".gz"},
            "Others": set()
        }
        moved = 0
        moves: list[dict] = []
        for item in os.listdir(desk):
            src = os.path.join(desk, item)
            if os.path.isdir(src) or item.lower() == "desktop.ini" or item.lower().endswith(".lnk"):
                continue
            ext = os.path.splitext(item)[1].lower()
            for cat, exts in cats.items():
                if ext in exts or cat == "Others":
                    dst_dir = os.path.join(desk, cat)
                    os.makedirs(dst_dir, exist_ok=True)
                    dst = os.path.join(dst_dir, item)
                    if not os.path.exists(dst):
                        shutil.move(src, dst)
                        moves.append({"src": src, "dst": dst})
                        moved += 1
                    break
        if moves:
            try:
                import json
                with open(self._undo_log_path(), "w", encoding="utf-8") as f:
                    json.dump({"time": time.time(), "moves": moves}, f)
            except Exception as e:
                logging.debug("organize undo log failed: %s", e)
        return f"Organized {moved} files on your Desktop." + (" Say undo organize to put them back." if moved else "")

    def undo_organize(self) -> str:
        import json
        try:
            with open(self._undo_log_path(), encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return "I have no desktop organizing to undo."
        restored = 0
        for mv in reversed(data.get("moves", [])):
            src, dst = mv["src"], mv["dst"]
            try:
                if os.path.exists(dst) and not os.path.exists(src):
                    shutil.move(dst, src)
                    restored += 1
                    parent = os.path.dirname(dst)
                    if not os.listdir(parent):
                        os.rmdir(parent)
            except Exception as e:
                logging.debug("undo move failed: %s", e)
        try:
            os.remove(self._undo_log_path())
        except OSError:
            pass
        return f"Restored {restored} files to your Desktop."

    # ------------------------------------------------------------------ resolver (EN-1/2)
    def _user_dirs(self) -> list[str]:
        dirs = [Config.FOLDER_SHORTCUTS.get("desktop"), Config.FOLDER_SHORTCUTS.get("documents"),
                Config.FOLDER_SHORTCUTS.get("downloads") or os.path.join(Config.USER_HOME, "Downloads")]
        return [d for d in dirs if d and os.path.isdir(d)]

    @staticmethod
    def _dedupe(paths: list[str]) -> list[str]:
        seen, uniq = set(), []
        for p in paths:
            n = os.path.normcase(os.path.abspath(p))
            if n not in seen:
                seen.add(n)
                uniq.append(p)
        return uniq

    def _exact_matches(self, key: str) -> list[str]:
        out: list[str] = []
        for d in self._user_dirs():
            try:
                for item in os.listdir(d):
                    if item.lower() == key:
                        out.append(os.path.join(d, item))
            except OSError:
                continue
        out.extend(self._index_obj.exact(key))
        return self._dedupe(out)

    def _partial_matches(self, key: str, limit: int = 6) -> list[str]:
        out: list[str] = []
        for d in self._user_dirs():
            try:
                for item in os.listdir(d):
                    if key in item.lower():
                        out.append(os.path.join(d, item))
            except OSError:
                continue
        if len(key) > 3:
            out.extend(self._index_obj.partial(key, limit=limit))
        return self._dedupe(out)[:limit]

    def resolve_item(self, query: str, exact_only: bool = False):
        """Resolve a spoken name ONCE. Returns (path, candidates).

        path is set only for one unambiguous target; otherwise candidates lists
        the choices the user must pick from (empty list = nothing found).
        """
        name = clean_target(query)
        if not name:
            return None, []
        if os.path.isabs(name) and os.path.exists(name):
            return name, []
        key = name.lower()
        cached = self._cache_get(key)
        if cached and (not exact_only or os.path.basename(cached).lower() == key):
            return cached, []
        for s_name, s_path in Config.FOLDER_SHORTCUTS.items():
            if key == s_name and os.path.exists(s_path):
                return s_path, []
        exact = self._exact_matches(key)
        if len(exact) == 1:
            self._cache_set(key, exact[0])
            return exact[0], []
        if len(exact) > 1:
            return None, exact[:6]
        partial = self._partial_matches(key)
        if exact_only:
            return None, partial
        if len(partial) == 1:
            self._cache_set(key, partial[0])
            return partial[0], []
        return None, partial

    def _find_item_path(self, name: str):
        path, cands = self.resolve_item(name)
        self.last_candidates = [] if path else cands
        return path

    def _ambiguous_reply(self, cands: list[str]) -> str:
        lines = [f"{i + 1}. {os.path.basename(p)} in {os.path.basename(os.path.dirname(p)) or os.path.dirname(p)}"
                 for i, p in enumerate(cands)]
        return "I found several matches: " + "; ".join(lines) + ". Please tell me which number you mean."

    # ------------------------------------------------------------------ rename (EN-11)
    def rename_item(self, cmd: str) -> str:
        """Renames a file or folder. Syntax: rename [old] to [new]"""
        parts = re.split(r"\s+(?:to|as)\s+", cmd.strip(), maxsplit=1, flags=re.IGNORECASE)
        if len(parts) < 2:
            return "Please say 'rename [old name] to [new name]'."

        old_name = clean_target(parts[0])
        new_name = parts[1].strip().strip("'\"").rstrip(".").strip()  # case preserved
        from utils.path_jail import is_basename_safe, is_system_location
        if not new_name or not is_basename_safe(new_name):
            return f"Rename failed: '{new_name}' is not a plain file/folder name."

        path, cands = self.resolve_item(old_name)
        if not path:
            self.last_candidates = cands
            if cands:
                return self._ambiguous_reply(cands)
            return f"I couldn't find '{old_name}' on your system."
        if is_system_location(path):
            return f"Rename failed: '{old_name}' is a protected system location."

        parent = os.path.dirname(os.path.abspath(path))
        if os.path.isfile(path):
            old_ext = os.path.splitext(path)[1]
            if "." not in new_name and old_ext:
                new_name += old_ext

        new_path = os.path.join(parent, new_name)
        if os.path.exists(new_path) and os.path.normcase(new_path) != os.path.normcase(os.path.abspath(path)):
            return f"Rename failed: '{new_name}' already exists."
        try:
            os.rename(path, new_path)
            self.last_rename = (path, new_path)
            with self._cache_lock:
                self._cache.clear()
            return f"Successfully renamed '{os.path.basename(path)}' to '{new_name}'."
        except Exception as e:
            logging.debug("rename failed: %s: %s", type(e).__name__, e)
            return f"Rename failed: {e}"

    # ------------------------------------------------------------------ delete (EN-1/2/22)
    def delete_path(self, path: str) -> str:
        """Delete exactly ``path`` (Recycle Bin only; refuses if that fails)."""
        from utils.path_jail import is_system_location
        if not path or not os.path.exists(path):
            return "That item no longer exists."
        if is_system_location(path):
            return f"Delete failed: '{os.path.basename(path)}' is a protected system location."
        try:
            self._recycle_or_remove(path)
            with self._cache_lock:
                self._cache.clear()
            return f"Moved '{os.path.basename(path)}' to the Recycle Bin."
        except RecycleBinError as e:
            return f"I could not move it to the Recycle Bin, so I did NOT delete it ({e})."
        except Exception as e:
            logging.debug("delete failed: %s: %s", type(e).__name__, e)
            return f"Delete failed: {e}"

    def delete_item(self, query: str) -> str:
        """Deletes ONE exactly-named file or folder; never guesses among partial matches."""
        path, cands = self.resolve_item(query, exact_only=True)
        if not path:
            self.last_candidates = cands
            if cands:
                return self._ambiguous_reply(cands) + " Nothing was deleted."
            return f"I couldn't find '{clean_target(query)}' to delete."
        return self.delete_path(path)

    def _recycle_or_remove(self, path: str):
        """Send item to the Windows Recycle Bin; raise RecycleBinError (never delete permanently) on failure."""
        if os.name != "nt":
            raise RecycleBinError("no Recycle Bin on this platform")
        try:
            import ctypes
            from ctypes import wintypes

            class _SHFILEOPSTRUCTW(ctypes.Structure):
                _fields_ = [
                    ("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT),
                    ("pFrom", wintypes.LPCWSTR), ("pTo", wintypes.LPCWSTR),
                    ("fFlags", wintypes.WORD), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR),
                ]
            fileop = _SHFILEOPSTRUCTW(
                None, 3, os.path.abspath(path) + "\0\0", None,
                0x0040 | 0x0010 | 0x0004, False, None, None
            )
            rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(fileop))
        except Exception as e:
            raise RecycleBinError(f"{type(e).__name__}") from e
        if rc != 0 or os.path.exists(path):
            raise RecycleBinError(f"shell error {rc}")

    # ------------------------------------------------------------------ save (EN-23)
    @staticmethod
    def _same_text(path: str, content: str) -> bool:
        try:
            with open(path, encoding="utf-8") as f:
                return f.read(len(content) + 2) == content.replace("\r\n", "\n").replace("\r", "\n")
        except (OSError, UnicodeDecodeError):
            return False

    @staticmethod
    def _backup(path: str) -> str:
        """Copy a file about to be replaced into Flexie's own data folder. "" = could not."""
        try:
            from utils.paths import data_file
            folder = data_file("replaced_files")
            os.makedirs(folder, exist_ok=True)
            base, ext = os.path.splitext(os.path.basename(path))
            copy = FileManager._unique_path(os.path.join(folder, f"{base} {time.strftime('%Y-%m-%d %H%M%S')}{ext}"))
            shutil.copy2(path, copy)
            return copy
        except OSError as e:
            logging.warning("backup of %s failed: %s", path, e)
            return ""

    @staticmethod
    def _unique_path(path: str) -> str:
        if not os.path.exists(path):
            return path
        base, ext = os.path.splitext(path)
        n = 2
        while os.path.exists(f"{base} ({n}){ext}"):
            n += 1
        return f"{base} ({n}){ext}"

    def save_file(self, content: str, filename: str) -> str:
        """Saves content in Documents; never overwrites an existing file (uses a unique name)."""
        from utils.path_jail import is_basename_safe
        clean_name = os.path.basename(filename.strip().replace("\\", "/"))
        if not is_basename_safe(clean_name):
            return "Save failed: Invalid or unsafe filename."
        loc = Config.FOLDER_SHORTCUTS.get("documents", Config.USER_HOME)
        from utils.file_names import BINARY_EXTS
        ext = os.path.splitext(clean_name)[1].lower()
        if not re.fullmatch(r"\.[a-z][a-z0-9]{0,7}", ext) or ext in BINARY_EXTS:      # "page.html" stays page.html
            clean_name += ".txt"

        path = self._unique_path(os.path.join(loc, clean_name))
        saved_name = os.path.basename(path)

        success = False
        err_msg = ""
        for _ in range(3):
            try:
                with open(path, "x", encoding="utf-8") as f:
                    f.write(content)
                if os.path.exists(path) and (len(content) == 0 or os.path.getsize(path) > 0):
                    success = True
                    break
            except FileExistsError:
                path = self._unique_path(path)
                saved_name = os.path.basename(path)
            except Exception as e:
                logging.debug("save failed: %s: %s", type(e).__name__, e)
                err_msg = str(e)
                time.sleep(0.2)

        if success:
            return f"File '{saved_name}' saved successfully in your Documents."
        try:
            import pyperclip
            pyperclip.copy(content)
            return f"Verification Alert: Failed to save file '{filename}'. Stored content on clipboard as fallback. Details: {err_msg}"
        except Exception as _e:
            logging.debug("clipboard fallback failed: %s", _e)
            return f"Failed to save file: {err_msg}"
