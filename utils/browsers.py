"""Find an installed browser by its spoken name and open a page or a local file in exactly that one."""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

EXE = {"edge": "msedge.exe", "chrome": "chrome.exe", "firefox": "firefox.exe", "brave": "brave.exe", "opera": "opera.exe",
       "vivaldi": "vivaldi.exe"}
LABEL = {"edge": "Microsoft Edge", "chrome": "Google Chrome", "firefox": "Firefox", "brave": "Brave", "opera": "Opera",
         "vivaldi": "Vivaldi"}
NAMES = r"(?:microsoft\s+|ms\s+|google\s+|mozilla\s+)?(?:edge|chrome|firefox|brave|opera|vivaldi)"


def key(name: str) -> str:
    """"Microsoft Edge" -> "edge"; "" when it is not a browser we know."""
    m = re.search(r"(edge|chrome|firefox|brave|opera|vivaldi)", (name or "").lower())
    return m.group(1) if m else ""


def find(name: str) -> str | None:
    """Path of the browser's program, from Windows' own list of installed apps. None = not installed."""
    exe = EXE.get(key(name))
    if not exe:
        return None
    if sys.platform == "win32":
        try:
            import winreg
            for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                try:
                    path = winreg.QueryValue(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}")
                except OSError:
                    continue
                path = os.path.expandvars((path or "").strip().strip('"'))
                if path and os.path.isfile(path):
                    return path
        except Exception as e:  # noqa: BLE001
            logging.debug("browser lookup %s: %s", exe, e)
    return shutil.which(exe) or shutil.which(exe[:-4])


def open_url(url: str, name: str) -> bool:
    """Open a web address in the named browser. False = refused, missing, or it did not start."""
    exe = find(name)
    if not exe or not re.match(r"https?://[^\s\"]+$", url or "", re.I):
        return False
    try:
        subprocess.Popen([exe, url], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except OSError as e:
        logging.debug("could not start %s: %s", exe, e)
        return False


def open_file(path: str, name: str) -> bool:
    """Open a local file in the named browser. False = that browser is missing or did not start."""
    exe = find(name)
    if not exe or not os.path.isfile(path):
        return False
    try:
        subprocess.Popen([exe, Path(path).resolve().as_uri()], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        return True
    except OSError as e:
        logging.debug("could not start %s: %s", exe, e)
        return False
