"""Chrome profiles: which window belongs to which profile, and opening / closing Chrome by profile or email.

    "close my adya chrome"            "close chrome for dhanush@example.com"     "close the personal profile chrome"
    "open chrome with my kce profile" "open gmail in my personal chrome"        "which chrome profiles are open"

How a window is matched: Chrome stamps each window with a per-profile taskbar id (AppUserModelID
"Chrome.UserData.Profile50" for the profile folder "Profile 50"). The profile names, shortcut names and signed-in
emails come from Chrome's own "Local State" file. Nothing is read from inside the pages.

Closing asks the window to close (like its X button), only that profile's windows, after a confirmation because all
of its tabs close. When a description fits several profiles ("kce" with three accounts), Flexie asks which.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field

USER_DATA = os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\User Data")


@dataclass
class Profile:
    folder: str                 # "Profile 50" / "Default"
    name: str                   # the profile's own name ("Dhanu(Adya.ai)")
    shortcut: str = ""          # "Dhanush (Dhanu(Adya.ai))"
    email: str = ""
    person: str = ""            # Google account's full name
    windows: list = field(default_factory=list)

    @property
    def label(self) -> str:
        return self.shortcut or self.name or self.folder

    def words(self) -> str:
        return " ".join([self.folder, self.name, self.shortcut, self.email, self.person]).lower()


def load_profiles(user_data: str = USER_DATA) -> list[Profile]:
    try:
        with open(os.path.join(user_data, "Local State"), encoding="utf-8") as f:
            cache = json.load(f)["profile"]["info_cache"]
    except (OSError, ValueError, KeyError):
        return []
    return [Profile(folder, str(v.get("name") or ""), str(v.get("shortcut_name") or ""), str(v.get("user_name") or ""),
                    str(v.get("gaia_name") or "")) for folder, v in cache.items()]


def _window_profile_id(hwnd: int) -> str:
    """'Profile50' from a Chrome window's AppUserModelID, '' for the default profile or on failure."""
    try:
        from win32com.propsys import propsys, pscon
        store = propsys.SHGetPropertyStoreForWindow(hwnd, propsys.IID_IPropertyStore)
        aumid = str(store.GetValue(pscon.PKEY_AppUserModel_ID).GetValue() or "")
    except Exception:  # noqa: BLE001
        return ""
    m = re.match(r"^Chrome(?:\.[^.]*)?\.UserData\.(?P<p>.+)$", aumid) or re.match(r"^Chrome\.(?P<p>Profile\w+)$", aumid)
    return m.group("p") if m else ""


def open_windows(profiles: list[Profile] | None = None, windows=None) -> list[Profile]:
    """Profiles with their open Chrome windows attached (only profiles that have at least one)."""
    from core.ui import uia
    profiles = profiles if profiles is not None else load_profiles()
    by_id = {p.folder.replace(" ", ""): p for p in profiles}
    windows = windows if windows is not None else [w for w in uia.list_windows(60) if w.process.lower() == "chrome.exe"]
    for p in profiles:
        p.windows = []
    for w in windows:
        pid = _window_profile_id(w.hwnd)
        p = by_id.get(pid) or (by_id.get("Default") if not pid else None)
        if p is not None:
            p.windows.append(w)
    return [p for p in profiles if p.windows]


_FILLER = re.compile(r"\b(?:my|the|a|an|of|for|with|in|on|as|using|profile|account|accounts|chrome|google|browser|"
                     r"window|windows|id|mail|email|e-mail|gmail|gemail|one|tab|tabs|please|all|and|or|then|open|it|"
                     r"that|this|there|at|dot|com)\b", re.I)
_TOKEN = re.compile(r"[a-z0-9]+(?:[._][a-z0-9]+)*")


def _tokens(text: str) -> set[str]:
    """Whole words of a profile's names (split on anything not a letter or digit), lower case."""
    return {t for t in re.split(r"[^a-z0-9]+", (text or "").lower()) if len(t) > 1}


def match(query: str, profiles: list[Profile]) -> list[Profile]:
    """Profiles that fit ``query`` best ("adya", "dhanush@x.com", "dhanushnataraj06 gmail", "profile 50").

    Whole words only ("and" never matches inside "Yeswanthchandran"). A spoken email name ("dhanushnataraj06",
    the part before @) wins over a profile's display name."""
    q = (query or "").lower().strip()
    if not q:
        return []
    email = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", q)
    if email:
        hits = [p for p in profiles if p.email.lower() == email.group(0)]
        return hits or [p for p in profiles if email.group(0) in p.email.lower()]
    folder = re.search(r"\bprofile\s*(\d+)\b", q)
    if folder:
        return [p for p in profiles if p.folder.replace(" ", "").lower() == f"profile{folder.group(1)}"]
    words = {w for w in _TOKEN.findall(_FILLER.sub(" ", q)) if len(w) > 1}
    if not words:
        return []
    scored = []
    for p in profiles:
        local = p.email.lower().split("@")[0] if p.email else ""
        score = 0.0
        for w in words:
            if local and w in (local, local.replace(".", ""), local.replace("_", "")):
                score += 5                                      # the email name itself
            elif w in _tokens(" ".join([p.name, p.shortcut, p.person, p.folder])) or w in _tokens(local):
                score += 1
        if score:
            scored.append((score, p))
    if not scored:
        return []
    best = max(s for s, _ in scored)
    return [p for s, p in scored if s == best]


def front_profile(profiles: list[Profile]) -> Profile | None:
    """The profile of the Chrome window in front ("this chrome"), or None when Chrome is not in front."""
    import ctypes

    from core.ui import uia
    hwnd = ctypes.windll.user32.GetForegroundWindow()
    win = next((w for w in uia.list_windows(60) if w.hwnd == int(hwnd)), None)
    if win is None or win.process.lower() != "chrome.exe":
        return None
    pid = _window_profile_id(win.hwnd)
    by_id = {p.folder.replace(" ", ""): p for p in profiles}
    p = by_id.get(pid) or (by_id.get("Default") if not pid else None)
    if p is not None:
        p.windows = [win]
    return p


def close_windows(profile: Profile) -> int:
    import ctypes
    for w in profile.windows:
        ctypes.windll.user32.PostMessageW(w.hwnd, 0x0010, 0, 0)      # WM_CLOSE, like the window's X button
    return len(profile.windows)


def chrome_exe() -> str | None:
    for p in (os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
              os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
              os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe")):
        if os.path.isfile(p):
            return p
    return shutil.which("chrome")


def open_profile(profile: Profile, url: str = "") -> bool:
    exe = chrome_exe()
    if not exe:
        return False
    args = [exe, f"--profile-directory={profile.folder}"]
    if url:
        args.append(url if re.match(r"^https?://", url) else "https://" + url)
    subprocess.Popen(args, close_fds=True)                           # noqa: S603 - fixed program, list of args
    return True
