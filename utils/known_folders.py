"""Where Windows really keeps Downloads, Desktop, Documents, Music, Pictures and Videos.

``<home>\\Downloads`` is only the default: people move these folders to another drive, and OneDrive moves Desktop and
Documents. Windows knows the real place (SHGetKnownFolderPath), so ask it.

Windows is asked only when ``home`` is the signed-in user's real profile. A test or an eval sandbox that sets its own
USERPROFILE gets ``<its home>\\Downloads`` and can never reach the user's real files.
"""
from __future__ import annotations

import ctypes
import logging
import os
import sys
import uuid

_IDS = {
    "profile": "5E6C858F-0E22-4760-9AFE-EA3317B67173",
    "downloads": "374DE290-123F-4565-9164-39C4925E467B",
    "desktop": "B4BFCC3A-DB2C-424C-B029-7FE99A87C641",
    "documents": "FDD39AD0-238F-46AF-ADB4-6C85480369C7",
    "music": "4BD8D571-6D19-48D3-BE97-422220080E43",
    "pictures": "33E28130-4E1E-4676-835A-98395C3BC3BB",
    "videos": "18989B1D-99B5-455B-841C-AB7C74E4DDFC",
}


def _ask_windows(name: str) -> str | None:
    if sys.platform != "win32" or name not in _IDS:
        return None
    ole32 = shell32 = None
    out = ctypes.c_wchar_p()
    try:
        shell32, ole32 = ctypes.WinDLL("shell32"), ctypes.WinDLL("ole32")
        guid = (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(_IDS[name]).bytes_le)
        shell32.SHGetKnownFolderPath.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p,
                                                 ctypes.POINTER(ctypes.c_wchar_p)]
        rc = shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(out))
        return out.value if rc == 0 and out.value else None
    except Exception as e:  # noqa: BLE001 - the plain default below still works
        logging.debug("known folder %s: %s: %s", name, type(e).__name__, e)
        return None
    finally:
        if ole32 is not None and out:
            ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
            ole32.CoTaskMemFree(out)


def _same(a: str, b: str) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def app_folder(parent: str, name: str) -> str:
    """Flexie's own folder inside a known folder. One made earlier in the plain default place keeps being used, so
    nobody loses sight of older models and reports."""
    old = os.path.join(os.path.expanduser("~"), parent.capitalize(), name)
    new = os.path.join(folder(parent), name)
    return old if os.path.isdir(old) and not os.path.isdir(new) else new


def folder(name: str, home: str | None = None) -> str:
    """Absolute path of a known folder ("downloads", "desktop", ...). Never raises, never creates anything."""
    key = name.strip().lower()
    home = home or os.path.expanduser("~")
    default = os.path.join(home, key.capitalize())
    real_home = _ask_windows("profile")
    if not real_home or not _same(real_home, home):
        return default
    return _ask_windows(key) or default
