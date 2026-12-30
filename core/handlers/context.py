import os
import re
import time

from engines.system import SystemCtrl

# Pasting into one of these runs the text line by line instead of writing it.
_COMMAND_WINDOWS = {"cmd", "powershell", "pwsh", "windowsterminal", "wt", "conhost", "openconsole", "mintty", "bash", "wsl",
                    "alacritty", "wezterm-gui", "putty", "regedit", "taskmgr"}


def _paste_target() -> tuple[str, bool]:
    """(program in front, it is Flexie's own window). Brings the window behind Flexie's panel to the front first."""
    from core.ui import mode, uia
    uia.front_target()
    return mode._front_program()[1].lower().removesuffix(".exe"), uia.own_window_in_front()


def _focus_editor(orch):
    """Bring the user's open document (or an editor) to the front; otherwise the window in front stays."""
    try:
        import pygetwindow as gw
        wins = []
        doc = orch.ctx.active_document
        if doc:
            wins = gw.getWindowsWithTitle(os.path.basename(doc))
        for title in ("Notepad", "Document", "txt", "Editor"):
            wins = wins or gw.getWindowsWithTitle(title)
        if wins:
            wins[0].activate()
            time.sleep(0.4)
    except Exception as fe:  # noqa: BLE001
        orch.logger.warning(f"Editor focus failure: {fe}")


def paste_text(orch, text: str, done: str, new_lines: int = 0) -> bool:
    """Paste ``text`` into the window in front and say so, or say why it was not pasted. It is on the clipboard either way."""
    import pyautogui
    import pyperclip
    clip_ok = False
    for attempt in range(3):
        try:
            pyperclip.copy(text)
            time.sleep(0.2)
            if pyperclip.paste() == text:
                clip_ok = True
                break
        except Exception as ce:  # noqa: BLE001
            orch.logger.warning(f"Clipboard copy attempt {attempt} failed: {ce}")
            time.sleep(0.1)
    try:
        program, own = _paste_target()
    except Exception as e:  # noqa: BLE001
        orch.logger.warning(f"Could not tell which window is in front: {e}")
        program, own = "", True
    if own or program in _COMMAND_WINDOWS:
        why = "I couldn't find a document to paste into" if own else f"I don't paste into {program}, it could run the text"
        orch.speak(f"{why}. " + ("It's on your clipboard: click where you want it and press Ctrl V." if clip_ok else
                                 "Open your document and ask me again."))
        return False
    try:
        for _ in range(new_lines):
            pyautogui.press("enter")
        if clip_ok:
            pyautogui.hotkey("ctrl", "v")
            time.sleep(0.3)
            orch.speak(done)
            return True
        orch.logger.warning("Clipboard verification failed completely. Reverting to physical typing fallback.")
        orch.speak("Clipboard paste failed. Typing response out for you.")
        pyautogui.typewrite(text[:500])
        if len(text) > 500:
            pyautogui.typewrite("\n[Text truncated due to length limits]")
        orch.speak("Completed typing fallback.")
        return True
    except Exception as e:  # noqa: BLE001  e.g. the mouse is in the corner (pyautogui's emergency stop)
        orch.logger.warning(f"Paste failed: {type(e).__name__}: {e}")
        orch.speak("I couldn't paste that." + (" It's on your clipboard: press Ctrl V where you want it." if clip_ok else ""))
        return False


def handle_paste_context_response(orch):
    response_text = orch.ctx.last_response
    if not response_text:
        orch.speak("I don't have any previous answer stored in this session to paste.")
        return True

    orch.speak("Pasting the answer.")

    _focus_editor(orch)
    paste_text(orch, response_text, "Pasted successfully.")
    return True


def handle_copy_context_response(orch):
    response_text = orch.ctx.last_response
    if not response_text:
        orch.speak("I don't have any previous answer stored in this session to copy.")
        return True
    import pyperclip
    pyperclip.copy(response_text)
    orch.speak("Copied the answer to your clipboard.")
    return True


def handle_save_active_context_file(orch):
    title = SystemCtrl.get_active_window_title()
    SystemCtrl.save_active_file()
    orch.speak(f"Saved your work in {title}.")
    return True


def handle_write_context_query(orch, cmd):
    query = cmd.split("write_context_query:")[1].strip()
    orch.speak(f"Researching {query} to write into your document.")
    raw_content = orch.brain.ask(f"Generate a clear, detailed response for: {query}.")
    content = re.sub(r"```(?:\w+)?\n(.*?)\n```", r"\1", raw_content, flags=re.DOTALL).strip()
    if "```" in content:
        content = content.replace("```", "")

    _focus_editor(orch)
    paste_text(orch, content, "Pasted context research successfully.")

    orch.ctx.update(last_response=content, query=query)
    return True


def handle_continue_context_query(orch, cmd):
    query = cmd.split("continue_context_query:")[1].strip()
    orch.speak("Elaborating and extending the previous context.")

    last_resp = orch.ctx.last_response or "empty context"
    prompt = (
        f"The user wants to continue/extend our previous response. The continuation request is: '{query}'.\n"
        f"Our last response was:\n{last_resp}\n\n"
        f"Generate the continuing content/points as requested, expanding on the topic. "
        f"Do NOT repeat the points already mentioned. Provide ONLY the new points/content to append."
    )
    raw_content = orch.brain.ask(prompt)
    content = re.sub(r"```(?:\w+)?\n(.*?)\n```", r"\1", raw_content, flags=re.DOTALL).strip()
    if "```" in content:
        content = content.replace("```", "")

    _focus_editor(orch)
    paste_text(orch, content, "Appended continuation points to your document.", new_lines=2)

    orch.ctx.update(last_response=last_resp + "\n\n" + content, query=query)
    return True


def handle_context_command(orch, cmd, silent=False):
    """Handles specialized context workflow commands emitted by ContextMemory.resolve()."""
    if cmd == "paste_context_response":
        return handle_paste_context_response(orch)
    if cmd == "copy_context_response":
        return handle_copy_context_response(orch)
    if cmd == "save_active_context_file":
        return handle_save_active_context_file(orch)
    if cmd.startswith("write_context_query:"):
        return handle_write_context_query(orch, cmd)
    if cmd.startswith("continue_context_query:"):
        return handle_continue_context_query(orch, cmd)
    if cmd == "repeat_last_reply":
        return handle_repeat_last_reply(orch)
    if cmd.startswith("rewrite_last_reply:"):
        return handle_rewrite_last_reply(orch, cmd.split(":", 1)[1])
    if cmd.startswith("context_ask:"):
        orch.speak(cmd[len("context_ask:"):])
        return True
    if cmd == "context_cancel":
        orch.speak("Okay, I won't open anything.")
        return True
    if cmd.startswith("open_path:"):
        return handle_open_path(orch, cmd[len("open_path:"):])
    if cmd.startswith("context_unresolved:"):
        return handle_context_unresolved(orch, cmd[len("context_unresolved:"):])
    if cmd.startswith(("artifact_open:", "artifact_run:", "artifact_edit:", "artifact_extend:")):
        from core.handlers.code_gen import handle_artifact_command
        return handle_artifact_command(orch, cmd)
    return False


def handle_open_path(orch, path):
    """Open a file or folder the user referred to ("open that file"), after checking it still exists."""
    import os
    path = (path or "").strip()
    if not path or not os.path.exists(path):
        orch.speak("I can't find that any more. It may have been moved or deleted.")
        return True
    try:
        os.startfile(path)
    except Exception as e:                      # noqa: BLE001 - report, never crash a voice command
        orch.speak(f"I couldn't open {os.path.basename(path)}. {type(e).__name__}.")
        return True
    orch.ctx.refs.push("folder" if os.path.isdir(path) else "file", path)
    orch.speak(f"Opened {os.path.basename(path.rstrip(chr(92) + '/')) or path}.")
    return True


_NOTHING_HELP = {
    "screenshot": "I don't have a screenshot to open. Say 'take a screenshot' first.",
    "screenshots": "I don't have a screenshot to open. Say 'take a screenshot' first.",
    "screen shot": "I don't have a screenshot to open. Say 'take a screenshot' first.",
    "project": "I haven't built a project yet. Ask me to build one.",
    "app": "I haven't built an app yet. Ask me to build one.",
    "link": "I haven't opened a page recently.", "page": "I haven't opened a page recently.", "tab": "I haven't opened a page recently.",
}


def handle_context_unresolved(orch, noun):
    noun = (noun or "").strip()
    orch.speak(_NOTHING_HELP.get(noun) or (
        "I'm not sure what you mean. I haven't made, opened or shown anything recently. "
        "Tell me the name, or ask me to take a screenshot or build something first."))
    return True


def handle_repeat_last_reply(orch):
    """Say the last thing again, word for word (no language model involved)."""
    text = getattr(orch.ctx, "last_spoken", None)
    if not text:
        orch.speak("I haven't said anything yet.")
        return True
    guard = getattr(orch, "tts_guard", None)
    if guard is not None and hasattr(guard, "forget"):
        guard.forget(text)               # a deliberate repeat must not be dropped as a duplicate
    orch.speak(text)
    return True


_REWRITE_PROMPT = {
    "shorter": "Rewrite the text below in at most two short sentences. Keep every fact and number. Reply with the rewritten text only.",
    "simpler": "Rewrite the text below in plain, simple words a ten-year-old would follow, in at most three short sentences. Reply with the rewritten text only.",
}


def handle_rewrite_last_reply(orch, how):
    text = getattr(orch.ctx, "last_spoken", None)
    if not text:
        orch.speak("I haven't said anything yet that I could shorten.")
        return True
    if len(text.split()) <= 8 and how == "shorter":
        orch.speak(text)                 # already short
        return True
    from core.llm_failure import is_failure_text
    prompt = _REWRITE_PROMPT.get(how, _REWRITE_PROMPT["shorter"]) + "\n\n<text>\n" + text[:2000] + "\n</text>"
    try:
        out = orch.brain.ask(prompt, max_tokens=160)
    except Exception:                    # noqa: BLE001 - a provider failure must not crash the command
        out = ""
    if not out or is_failure_text(out):
        orch.speak("I couldn't rewrite that right now. Here is what I said: " + text[:200])
        return True
    orch.speak(out.strip())
    return True
