import re

from utils.config import Config


def handle_browser_navigate(orch, c):
    url = re.sub(r"^\s*(?:please\s+)?(?:open\s+it\s+again|open|go\s+to|navigate\s+to|take\s+me\s+to|browse\s+to|visit)\b"
                 r"\s*(?:(?:the\s+)?(?:website|url|site)\b)?", "", c, flags=re.I).strip()
    is_url = bool(url) and " " not in url and (
        url.startswith(("http://", "https://", "file://", "localhost")) or "." in url
    )
    if not is_url:
        orch.speak(f"'{url}' doesn't look like a web address. Searching for it instead.")
        res = orch.browser.search_in_browser(url) if url else "No URL provided."
        orch.speak(res)
        return True
    orch.speak(f"Navigating to {url}...")
    res = orch.browser.navigate(url)
    orch.ctx.update(url=url)
    orch.speak(res)
    return True


def _field_and_text(c: str) -> tuple[str, str]:
    """(field, text) of 'fill the email with a@b.c' / 'type hello into the search box'. '' for what was not said."""
    parts = re.split(r"\s+(?:with|as)\s+", c.strip(), maxsplit=1)
    if len(parts) == 1:
        m = re.match(r"\s*(?:please\s+)?type\s+(?P<text>.+?)\s+(?:in|into)\s+(?:the\s+)?(?P<field>.+?)\s*$", c)
        if m:
            return m.group("field"), m.group("text")
    field = re.sub(r"^\s*(?:please\s+)?(?:fill(?:\s+(?:in|field))?|type(?:\s+in(?:to)?)?)\b", "", parts[0]).strip()
    return field, parts[1].strip() if len(parts) > 1 else ""


def handle_browser_control(orch, c):
    if "hover" in c:
        target = re.sub(r"\bhover(?:\s+(?:over|on))?\b", "", c, count=1).strip()
        orch.speak(orch.browser.hover_element(target))
    elif "select" in c and "from" in c:
        parts = re.split(r"\s+from\s+", re.sub(r"^(select|choose)\s+", "", c).strip())
        if len(parts) >= 2:
            opt, target = parts[0].strip(), parts[1].strip()
            orch.speak(orch.browser.select_dropdown(target, opt))
        else:
            orch.speak(orch.browser.click_element(c))
    elif "click" in c:
        target = re.sub(r"\bclick(?:\s+on)?(?:\s+the)?\b", "", c, count=1).strip()
        orch.ctx.update(selector=target)

        # SAFETY CHECK
        if orch.browser.is_risky(target):
            orch.browser.highlight_element(target)
            if not orch.voice.confirm(f"{Config.USER_NAME}, clicking '{target}' might be a sensitive action. Are you sure you want me to proceed?"):
                orch.speak("Action cancelled for security.")
                return True

        orch.speak(orch.browser.click_element(target))
    elif re.search(r"\b(?:fill|type)\b", c):
        target, val = _field_and_text(c)
        if not target or not val:              # never type a made-up value into the user's form
            orch.speak(f"What should I type{f' into {target}' if target else ''}? "
                       f"Say 'fill {target or 'the field name'} with', then the text.")
            return True
        orch.speak(orch.browser.fill_field(target, val))
    elif "scroll" in c:
        direction = "up" if re.search(r"\bup\b", c) else "down"
        orch.speak(orch.browser.scroll(direction))
    elif "capture" in c or "screenshot" in c:
        orch.speak(orch.browser.capture_page())
    return True


def handle_browser_tabs(orch, c):
    if "new" in c:
        url = re.sub(r"\b(?:open\s+)?(?:a\s+)?new\s+tab\b(?:\s+(?:with|for|to)\b)?", "", c).strip()
        if not url:
            url = "https://www.google.com"
        orch.speak(orch.browser.new_tab(url))
    elif "close" in c:
        orch.speak(orch.browser.close_current_tab())
    elif "switch" in c or "go to" in c or "index" in c or "tab" in c:
        # Try to find a number in the command
        match = re.search(r"\d+", c)
        if match:
            idx = int(match.group())
            orch.speak(orch.browser.switch_tab(idx))
        else:
            orch.speak(orch.browser.list_tabs())
    elif "list" in c or "show" in c:
        orch.speak(orch.browser.list_tabs())
    return True


def handle_browser_extract(orch, c):
    if "research" in c or "multi tab" in c or "deep search" in c:
        query = re.sub(r"\b(research|multi tab research on|multi tab|deep search on|deep search)\b", "", c).strip()
        res = orch.browser.multi_tab_research(query, orch.brain)
    elif "interactive" in c or "buttons" in c or "fields" in c or "elements" in c:
        res = orch.browser.extract_interactive_elements()
    elif "table" in c:
        res = orch.browser.extract_page_data("tables")
    elif "summarize" in c:
        res = orch.browser.get_summary(orch.brain)
    elif "links" in c:
        res = "Found links: " + orch.browser.extract_page_data("links")
    else:
        res = orch.browser.extract_page_data("text")
    orch.ctx.update(last_response=res)
    orch.speak(res)
    return True


def handle_gmail(orch):
    orch.speak("Checking your Gmail inbox...")
    # Try EmailEngine first (direct IMAP)
    try:
        emails = orch.email.get_unread_emails(count=5)
        if emails and "credentials are missing" not in emails[0].lower() and "could not" not in emails[0].lower():
            for e in emails:
                orch.speak(e)
            orch.ctx.update(last_response="\n".join(emails))
            return True
    except Exception as e:
        orch.logger.warning(f"EmailEngine failed: {e}")
    # Fallback to browser automation
    orch.speak(orch.browser.gmail_read_unread())
    return True
