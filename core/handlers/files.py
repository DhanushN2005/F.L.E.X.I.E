import os
import re


def handle_file_rename(orch, c):
    orch.files.last_rename = None
    orch.speak(orch.files.rename_item(_as_typed(orch, c)))
    done = getattr(orch.files, "last_rename", None)
    if done and hasattr(orch, "push_undo"):
        def back(old=done[0], new=done[1]):
            if not os.path.exists(new) or (os.path.exists(old) and os.path.normcase(old) != os.path.normcase(new)):
                return f"I can't undo that rename: {os.path.basename(new)} was moved or the old name is taken."
            os.rename(new, old)
            return f"Renamed it back to {os.path.basename(old)}."
        orch.push_undo("the rename", back)
        orch.ctx.update(last_path=done[1])
    return True


_NUMBER_WORDS = {"one": 1, "first": 1, "two": 2, "second": 2, "three": 3, "third": 3,
                 "four": 4, "fourth": 4, "five": 5, "fifth": 5, "six": 6, "sixth": 6}


def _choose_candidate(orch, cands):
    """Read the candidates back and wait for a number or a name. Returns a path or None."""
    listing = "; ".join(f"{i + 1}: {os.path.basename(p)}" for i, p in enumerate(cands))
    orch.speak(f"I found {len(cands)} matches. {listing}. Which one? Say the number or the name.")
    names = [os.path.basename(p).lower() for p in cands]

    def is_choice(text):                      # a number or one of the names; anything else is a new command
        t = text.lower().strip(" .!?")
        return bool(re.fullmatch(rf"(?:the\s+)?(?:number\s+)?(?:\d+|{'|'.join(_NUMBER_WORDS)})(?:\s+one)?", t)
                    or re.fullmatch(r"cancel|none|no|stop|never\s*mind", t)
                    or (len(t) >= 2 and any(t in n for n in names)))
    from core import answer_box
    ans = answer_box.listen_or_type(orch.voice, timeout=8, accept=is_choice).strip()
    if not ans or re.fullmatch(r"(?:cancel|none|no|stop|never\s*mind)[.!?]*", ans.lower()):
        return None
    low = ans.lower()
    m = re.search(r"\b(\d+)\b", low)
    idx = int(m.group(1)) if m else next((n for w, n in sorted(_NUMBER_WORDS.items(), key=lambda kv: -len(kv[0])) if re.search(rf"\b{w}\b", low)), 0)
    if 1 <= idx <= len(cands):
        return cands[idx - 1]
    named = [p for p in cands if os.path.basename(p).lower() == low or low in os.path.basename(p).lower()]
    return named[0] if len(named) == 1 else None


def handle_file_delete(orch, c):
    from engines.files import clean_target
    resolver = getattr(orch.files, "resolve_item", None)
    if resolver is None:  # minimal file managers without a resolver
        target = clean_target(c)
        if orch.voice.confirm(f"Are you absolutely sure you want to delete '{target}'?"):
            orch.speak(orch.files.delete_item(c))
        else:
            orch.speak("Deletion cancelled.")
        return True

    path, cands = resolver(c, exact_only=True)  # resolve ONCE
    if not path:
        if not cands:
            orch.speak(f"I couldn't find '{clean_target(c)}' to delete.")
            return True
        path = _choose_candidate(orch, cands)
        if not path:
            orch.speak("I could not tell which one you meant, so nothing was deleted.")
            return True
    if orch.voice.confirm(f"Delete '{path}'? It will be moved to the Recycle Bin."):
        orch.speak(orch.files.delete_path(path))  # delete exactly the confirmed path
    else:
        orch.speak("Deletion cancelled.")
    return True


def _as_typed(orch, c: str) -> str:
    """``c`` with the capitals the user used ("Test5.html"); handlers get lower-cased text."""
    raw = getattr(orch, "_raw_command", None)
    if isinstance(raw, str):
        at = raw.lower().find(c.lower().strip())
        if at >= 0 and len(raw.lower()) == len(raw):
            return raw[at:at + len(c.strip())]
    return c


def _ask_replace_or_keep(orch):
    """Question for a file name that is taken. Returns "replace", "keep" or "cancel"; silence keeps both files."""
    def ask(path: str) -> str:
        from core import answer_box
        orch.speak(f"{os.path.basename(path)} already exists there. Replace it, or keep both?")
        words = r"\b(?:replace|overwrite|keep|both|cancel|stop|never\s*mind|don'?t|no|yes)\b"
        ans = answer_box.listen_or_type(orch.voice, timeout=8, accept=lambda t: bool(re.search(words, t.lower()))
                                        and len(t.split()) <= 6).lower()
        if re.search(r"\b(?:cancel|stop|never\s*mind)\b", ans):
            return "cancel"
        if re.search(r"\b(?:replace|overwrite)\b", ans) and not re.search(r"\b(?:don'?t|not|no)\b", ans):
            return "replace"
        return "keep"                                    # "keep both", a bare yes / no, or no answer: nothing is lost
    return ask


def handle_file_save(orch, c):
    from utils.file_names import wanted_name, without_name
    typed = _as_typed(orch, c)
    c = without_name(typed, wanted_name(typed)[0]).lower()     # words inside the file name are not a topic
    content = ""
    # Advanced: If it's a 'create about' request OR a code request, use AI to generate content
    if re.search(r"\b(?:content of|about|code|script|py|python|program)\b", c):
        query = c
        if "content of" in c:
            query = c.split("content of")[-1].strip()
        elif "about" in c:
            query = c.split("about")[-1].strip()

        orch.speak(f"Researching {query} to save into your document.")
        raw_content = orch.brain.ask(f"Generate the code or summary for: {query}. If it's code, provide ONLY the code.")
        # Strip markdown backticks if present
        content = re.sub(r"```(?:\w+)?\n(.*?)\n```", r"\1", raw_content, flags=re.DOTALL).strip()
        if "```" in content:
            content = content.replace("```", "")  # Final safety strip
    elif orch.ctx.last_response:
        content = orch.ctx.last_response
    elif orch.ctx.last_query:
        content = f"Contextual notes on: {orch.ctx.last_query}"

    # Context chaining: if we just created a folder, save it there
    t_dir = None
    if orch.ctx.last_path and os.path.isdir(orch.ctx.last_path):
        t_dir = orch.ctx.last_path

    res = orch.files.create_document(typed, content, target_dir=t_dir, on_exists=_ask_replace_or_keep(orch))
    if hasattr(orch.files, "last_created_path") and orch.files.last_created_path:
        orch.ctx.update(active_document=orch.files.last_created_path, last_path=orch.files.last_created_path)
    orch.speak(res)
    return True


def _open_target(c: str) -> str:
    """'open the theater folder' -> 'theater'. Only whole words at the ends go: 'find application form' keeps its name."""
    t = re.sub(r"^\s*(?:please\s+)?(?:find|open)\b\s*(?:(?:the|my)\b\s*)?(?:(?:folder|app)\b\s*(?:(?:called|named)\b\s*)?)?",
               "", c, flags=re.I)
    t = re.sub(r"\s+(?:folder|app)\s*[.!?]*$", "", t, flags=re.I).strip()
    return t or c.strip()


def handle_file_op(orch, c):
    if "undo" in c and ("organi" in c or "desktop" in c) and hasattr(orch.files, "undo_organize"):
        orch.speak(orch.files.undo_organize())
    elif "organize" in c or "clean" in c:
        orch.speak(orch.files.organize_desktop())
        if hasattr(orch, "push_undo") and hasattr(orch.files, "undo_organize"):
            orch.push_undo("organizing the desktop", orch.files.undo_organize)
    elif "create" in c or "new folder" in c:
        path = orch.files.create_folder(_as_typed(orch, c))
        orch.ctx.update(last_path=path)
        if hasattr(orch, "push_undo") and path and os.path.isdir(path):
            def _remove(p=path):
                try:
                    os.rmdir(p)                       # only ever removes an EMPTY folder
                except OSError:
                    return f"{os.path.basename(p)} isn't empty any more, so I left it."
                return f"Removed the folder {os.path.basename(p)}."
            orch.push_undo("the new folder", _remove)
        orch.speak(f"Created folder '{os.path.basename(path)}' at {os.path.dirname(path)}.")
    else:
        # Default to searching and opening
        target = _open_target(c)
        res = orch.files.open_item(target)
        if hasattr(orch.files, "last_opened_path") and orch.files.last_opened_path:
            orch.ctx.update(active_document=orch.files.last_opened_path, last_path=orch.files.last_opened_path)
        cands = getattr(orch.files, "last_candidates", None)
        if cands and res.startswith("I found several") and hasattr(orch.files, "open_path"):
            chosen = _choose_candidate(orch, list(cands))
            res = orch.files.open_path(chosen) if chosen else "Okay, I did not open anything."
        orch.speak(res)
    return True


def handle_knowledge_search(orch, c):
    if "recent" in c:
        orch.speak(orch.knowledge.list_recent_documents())
    else:
        query = re.sub(r"\b(search my files for|search my files|find in my documents|what do my notes say about)\b", "", c).strip()
        if "what do my notes say about" in c:
            # The user explicitly asked a question about their files: only now may
            # file previews be sent to the LLM.
            orch.speak(orch.knowledge.search_my_files(query, use_llm=True))
        else:
            orch.speak(orch.knowledge.search_my_files(query))
    return True
