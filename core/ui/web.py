"""Interactive mode inside Flexie's own browser (engines/browser.py, Playwright): the page's real controls.

When the window in front is Flexie's browser, ui_look reads the page itself instead of Windows' view of it: every
visible button, link, field, checkbox, tab, menu item and option, numbered like the desktop table. Each control is
tagged with a data-flexie-id attribute, so an action finds exactly that element again; before acting its role and
name are compared with the table and a changed element is refused (stale), like the desktop side.

This works on any site (Gmail, Calendar, account pickers, forms), because it reads the page's HTML and ARIA roles.
Your own Chrome is not driven this way (Flexie cannot attach to it); there the pointer fallback is used.
"""
from __future__ import annotations

import ctypes
import time

from core.ui.uia import Element, Snapshot, Stale, UIUnavailable

MAX = 150

COLLECT_JS = r"""
(max) => {
  const sel = 'a[href],button,input,select,textarea,[contenteditable="true"],[role=button],[role=link],[role=tab],' +
              '[role=menuitem],[role=menuitemcheckbox],[role=menuitemradio],[role=option],[role=checkbox],[role=radio],' +
              '[role=switch],[role=combobox],[role=textbox],[role=searchbox],[role=treeitem],[role=gridcell],[tabindex]';
  document.querySelectorAll('[data-flexie-id]').forEach(e => e.removeAttribute('data-flexie-id'));
  const vw = innerWidth, vh = innerHeight, out = [];
  const nameOf = (el) => {
    const lb = el.getAttribute('aria-labelledby');
    if (lb) { const t = lb.split(/\s+/).map(i => (document.getElementById(i) || {}).innerText || '').join(' ').trim(); if (t) return t; }
    const l = el.getAttribute('aria-label') || el.getAttribute('title') || el.getAttribute('alt') || el.placeholder;
    if (l) return l;
    const f = el.labels && el.labels[0];                     // <label for=...> or a label around the field
    if (f) { const t = [...f.childNodes].filter(n => !n.contains(el)).map(n => n.textContent).join(' ').trim(); if (t) return t; }
    if (['checkbox', 'radio'].includes(el.type)) return '';   // its value ("on") is a code, not a name
    return (el.innerText || el.value || '').toString();
  };
  const roleOf = (el) => {
    const r = el.getAttribute('role'); if (r) return r;
    const t = el.tagName.toLowerCase(), ty = (el.type || '').toLowerCase();
    if (t === 'a') return 'link'; if (t === 'button') return 'button'; if (t === 'select') return 'combobox';
    if (t === 'textarea' || el.isContentEditable) return 'textbox';
    if (t === 'input') return ({checkbox:'checkbox', radio:'radio', submit:'button', button:'button', reset:'button',
                               range:'slider', search:'searchbox'})[ty] || 'textbox';
    return 'generic';
  };
  const dialog = document.querySelector('[role=dialog][aria-modal=true],[role=alertdialog],dialog[open]');
  for (const el of document.querySelectorAll(sel)) {
    if (out.length >= max) break;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2 || r.bottom < 0 || r.right < 0 || r.top > vh || r.left > vw) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || cs.opacity === '0') continue;
    if (dialog && !dialog.contains(el)) continue;            // a modal dialog is on top: only its controls count
    const role = roleOf(el);
    if (role === 'generic' && !el.onclick && el.tabIndex < 0) continue;
    const id = out.length + 1;
    el.setAttribute('data-flexie-id', String(id));
    const pw = (el.type || '').toLowerCase() === 'password';
    out.push({id, role, name: nameOf(el).replace(/\s+/g, ' ').trim().slice(0, 80),
              value: pw || ['checkbox', 'radio', 'button', 'submit'].includes((el.type || '').toLowerCase()) ? '' :
                     ((el.selectedOptions && el.selectedOptions[0] ? el.selectedOptions[0].text : el.value || '') + '').slice(0, 60),
              password: pw,
              enabled: !(el.disabled || el.getAttribute('aria-disabled') === 'true'),
              checked: el.checked === true || el.getAttribute('aria-checked') === 'true'});
  }
  return {title: document.title, url: location.href, text: (document.body ? document.body.innerText : '').slice(0, 20000), dialog: dialog ? (dialog.innerText || '').replace(/\s+/g,' ').slice(0, 300) : '', items: out};
}
"""

ROLE_MAP = {"textbox": "edit", "searchbox": "edit", "combobox": "combobox", "link": "link", "button": "button",
            "checkbox": "checkbox", "switch": "checkbox", "radio": "radio", "tab": "tabitem", "menuitem": "menuitem",
            "menuitemcheckbox": "menuitem", "menuitemradio": "menuitem", "option": "listitem", "treeitem": "treeitem",
            "gridcell": "dataitem", "slider": "slider", "generic": "button"}


def _engine(orch):
    br = getattr(orch, "browser", None)
    page = getattr(br, "page", None) if br is not None else None
    if page is None:
        return None
    try:
        if page.is_closed():
            return None
    except Exception:  # noqa: BLE001
        return None
    return br


def _foreground_title() -> str:
    user32 = ctypes.windll.user32
    hwnd = user32.GetForegroundWindow()
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def in_front(orch) -> bool:
    """True when the window in front is Flexie's own browser showing its current page."""
    br = _engine(orch)
    if br is None:
        return False
    try:
        title = br._worker().call(lambda: br.page.title(), timeout=5)
    except Exception:  # noqa: BLE001
        return False
    return bool(title) and title.strip() in _foreground_title()


def snapshot(orch) -> Snapshot:
    br = _engine(orch)
    if br is None:
        raise UIUnavailable("Flexie's browser is not open")
    t0 = time.perf_counter()
    data = br._worker().call(lambda: br.page.evaluate(COLLECT_JS, MAX), timeout=15)
    els = []
    for it in data.get("items", []):
        e = Element(int(it["id"]), ROLE_MAP.get(it["role"], "button"), it.get("name", ""), it.get("value", ""),
                    bool(it.get("enabled", True)), password=bool(it.get("password")),
                    state="checked" if it.get("checked") else "")
        e.com = ("web", it["role"], it.get("name", ""))
        els.append(e)
    snap = Snapshot(data.get("title", "")[:80], "flexie-browser", 0, els, modal=bool(data.get("dialog")),
                    read_ms=round((time.perf_counter() - t0) * 1000, 1))
    snap.web = True                              # type: ignore[attr-defined]
    snap.page_text = data.get("text", "")        # type: ignore[attr-defined]  # only compared, never sent to the AI
    snap.url = data.get("url", "")               # type: ignore[attr-defined]
    snap.dialog = data.get("dialog", "")         # type: ignore[attr-defined]
    return snap


def act(orch, snap: Snapshot, el_id: int, action: str, text: str = "") -> str:
    """press | type | focus | select on page control #el_id, re-checked first."""
    el = snap.get(el_id)
    if el is None:
        raise ValueError(f"there is no control #{el_id} in the current table")
    br = _engine(orch)
    if br is None:
        raise UIUnavailable("Flexie's browser is not open")
    if action == "type" and el.password:
        raise ValueError("Flexie never types into a password field")

    def run():
        loc = br.page.locator(f'[data-flexie-id="{el_id}"]').first
        if loc.count() == 0:
            raise Stale(f"#{el_id} is gone")
        info = "" if el.role in ("checkbox", "radio", "combobox", "edit") else \
            loc.evaluate("e => ((e.getAttribute('aria-label') || e.getAttribute('title') || e.getAttribute('alt') "
                            "|| e.placeholder || e.innerText || e.value || '') + '').replace(/\\s+/g,' ').trim().slice(0,80)")
        if el.name and info and info != el.name and not (el.name in info or info in el.name):
            raise Stale(f"#{el_id} changed since the table was read")
        if action == "press":
            loc.click(timeout=5000)
            return f"pressed #{el_id}"
        if action == "type":
            try:
                loc.fill(text, timeout=5000)
            except Exception:  # noqa: BLE001 - contenteditable editors (Gmail's body) do not support fill
                loc.click(timeout=5000)
                br.page.keyboard.type(text, delay=10)
            return f"typed into #{el_id}"
        if action == "focus":
            loc.focus(timeout=5000)
            return f"focused #{el_id}"
        if action == "select":
            loc.select_option(label=text, timeout=5000)
            return f"chose '{text}' in #{el_id}"
        raise ValueError(f"unknown action {action!r}")
    return br._worker().call(run, timeout=20)
