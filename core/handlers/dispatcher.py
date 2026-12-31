import functools
import json
import logging
import re
import threading

from core.handlers.age import handle_age
from core.handlers.agents import handle_capability_delegation
from core.handlers.alarm import handle_alarm
from core.handlers.automation import handle_automation
from core.handlers.awareness import handle_awareness
from core.handlers.body_metrics import handle_body_metrics
from core.handlers.browser import (
    handle_browser_control,
    handle_browser_extract,
    handle_browser_navigate,
    handle_browser_tabs,
)
from core.handlers.clipboard_mgr import handle_clipboard_mgr
from core.handlers.code_gen import handle_artifact_command, handle_code_gen
from core.handlers.code_search import handle_local_code_search
from core.handlers.color_info import handle_color
from core.handlers.converter import handle_convert
from core.handlers.dev import handle_briefing, handle_clipboard, handle_dev_explain, handle_intel
from core.handlers.dictionary import handle_dictionary
from core.handlers.facts import handle_facts
from core.handlers.files import (
    handle_file_delete,
    handle_file_op,
    handle_file_rename,
    handle_file_save,
    handle_knowledge_search,
)
from core.handlers.hash_encoder import handle_hash
from core.handlers.image_gen import handle_image_gen
from core.handlers.ip_lookup import handle_ip_lookup
from core.handlers.jokes import handle_jokes
from core.handlers.json_fmt import handle_json
from core.handlers.lorem import handle_lorem
from core.handlers.mail import handle_mail
from core.handlers.media import handle_media, handle_play_youtube, handle_youtube
from core.handlers.memory_system import handle_memory_system
from core.handlers.news import handle_news
from core.handlers.notification import handle_notification
from core.handlers.password import handle_password
from core.handlers.pdf import handle_pdf
from core.handlers.pomodoro import handle_pomodoro
from core.handlers.qrcode import handle_qr
from core.handlers.quotes import handle_quotes
from core.handlers.reminders import handle_list_reminders, handle_remind
from core.handlers.research import handle_research
from core.handlers.search import handle_search
from core.handlers.summarize import handle_summarize
from core.handlers.system import (
    handle_app_op,
    handle_auto_save,
    handle_brightness,
    handle_comm,
    handle_exit,
    handle_mode,
    handle_mode_prefix,
    handle_power,
    handle_save_active,
    handle_snap,
    handle_undo,
    handle_voice,
    handle_volume,
)
from core.handlers.text_tools import handle_text_tools
from core.handlers.tip import handle_tip
from core.handlers.todo import handle_todo
from core.handlers.tools import handle_calc, handle_memory, handle_status, handle_translate
from core.handlers.uuid import handle_uuid
from core.handlers.vision import handle_camera_capture, handle_vision
from core.handlers.weather import handle_weather
from core.handlers.wiki import handle_wiki
from core.jobs.handler import handle_job_intent
from core.router import is_volume_command
from utils.config import Config

# "snap chrome left", "please minimize the window", "make the window maximize": a window command from its first words or
# its last one. "how do I minimize costs" is not one.
_SNAP = re.compile(r"^(?!.*\b(?:costs?|expenses?|profits?|risks?|loss(?:es)?|waste|errors?|function|spending|time)\b)"
                   r"\s*(?:(?:hey\s+)?flexi\w*[, ]+)?(?:please\s+)?(?:(?:can|could|will|would)\s+you\s+)?(?:please\s+)?"
                   r"(?:snap\s|maximi[sz]e\b|minimi[sz]e\b|split\s+(?:the\s+)?screen\b|(?:put|move)\s+(?:the\s+)?(?:notepad|chrome|edge)\b)"
                   r"|^\s*(?:make\s+)?(?:(?:the|this|my)\s+)?(?:window|notepad|chrome|edge|spotify|vscode|calculator|word|it)\s+"
                   r"(?:maximi[sz]e|minimi[sz]e)d?\s*[.!]*$", re.I)
# What the router (or the model) calls a window command; every other intent has its own meaning ("snap a photo").
_SNAP_INTENTS = {"", "conversational", "app_op", "media", "youtube", "browser_control", "browser_navigate", "browser_tab", "status",
                 "social"}
_STOP_WORDS = re.compile(r"\b(?:stop|end|exit|off|disable|quit|leave|finish)\b", re.I)
_YOUTUBE_HOME = re.compile(r"\s*(?:open|launch|go\s+to|start)\s+(?:youtube|yt)\s*[.!]*\s*", re.I)
_BRIGHTNESS = re.compile(r"^(?!.*\b(?:photo|image|picture|video|star|stars|sun|css|python|function)\b)"
                         r"(?!.*\bwhat\s+does\b).*\bbrightness\b", re.I)


def _run_macro(orch, c, silent):
    """'run macro morning' / 'start coding mode': run that macro or routine. A plain mode name still switches the mode."""
    from core.features import routines
    text = re.sub(r"^\s*(?:(?:hey\s+)?flexi\w*[, ]+)?(?:please\s+)?", "", c or "", flags=re.I).strip(" .!?")
    asked = re.match(r"(?:run|start|activate|play|execute|launch)\s+(?:the\s+|my\s+)?macro\b\s*(?:called\s+|named\s+)?(?P<name>.*)$",
                     text, re.I)
    known = routines.all_routines(orch)
    name = asked.group("name") if asked else text
    for cand in (name, re.sub(r"^(?:run|begin|enter|activate|start)\s+", "", name, flags=re.I), f"start {name}",
                 re.sub(r"^(?:begin|enter|activate)\s+coding.*$", "start coding mode", name, flags=re.I)):
        key = routines._norm(cand)
        if key and key in known:
            return routines.handle_run(orch, f"run routine {key}")
    if not asked and re.search(r"\bmode\b", text, re.I):
        return handle_mode(orch, c, silent)
    listing = ", ".join(sorted(known)) or "none yet"
    orch.speak((f"I don't have a macro called '{name}'. " if name else "Which macro? ") + f"You have: {listing}. "
               "To make one, say 'create a routine called morning: open chrome, play lofi music'.")
    return True


SOCIAL_RESPONSES = {
    "hi": "Hey there! How can I help you?",
    "hello": "Hello! What can I do for you?",
    "hey flexie": "Hey! I'm here and ready.",
    "hey there": "Hey! What's up?",
    "how are you": "I'm doing great, thanks for asking! How can I assist you?",
    "good morning": "Good morning! Hope you're having a great day. What can I help with?",
    "good night": "Good night! Sleep well. I'll be here when you need me.",
    "thanks": "You're welcome!",
    "thank you": "Happy to help!",
    "what's up": "Not much, just here and ready to assist! What do you need?",
    "are you there": "Yes, I'm here! What can I do for you?",
}


def handle_social(orch, c):
    orch.send_to_ui("STATE", "PROCESSING")
    cmd = c.strip().lower()
    cmd = re.sub(r"^(flexi|flexie|hey flexie|ok flexie)\b", "", cmd).strip()
    cmd = re.sub(r"^[,\.\!\?\s]+", "", cmd).strip()
    for trigger, response in SOCIAL_RESPONSES.items():
        if cmd == trigger or cmd.startswith(trigger):
            from core import modes
            response = modes.social_reply(getattr(orch, "current_mode", None), trigger, response)     # focus / minimal / hacker stay short
            orch.ctx.update(last_response=response, query=c)
            recorder = getattr(orch, "record_response", None)
            if callable(recorder):
                recorder(response)
            orch.speak(response, record_chat=False)
            return True
    return handle_conversational(orch, c)


def _record_conversation_response(orch, response):
    recorder = getattr(orch, "record_response", None)
    if callable(recorder):
        recorder(response)
        return
    add_chat = getattr(getattr(orch, "memory", None), "add_chat", None)
    if callable(add_chat) and response:
        add_chat("Flexie", response)


def _conversation_history(orch, current_query):
    getter = getattr(orch, "get_conversation_history", None)
    if callable(getter):
        return getter(current_query=current_query, limit=Config.CONVERSATION_HISTORY_TURNS) or []
    return []


def handle_conversational(orch, c):
    if re.fullmatch(r"(?:ok(?:ay)?\s+|no\s+|yeah\s+)?(?:skip(?:\s+(?:that|those|it|this))?|never\s*mind|forget\s+(?:it|that)|leave\s+it|ignore\s+(?:that|it|this))[.!]?", (c or "").strip().lower()):
        orch.speak("Okay.")  # a dismissal: acknowledge instantly, no model call
        return True
    if re.fullmatch(r"(?:please\s+)?(?:stop|stop\s+it|stop\s+that|stop\s+talking|stop\s+speaking|be\s+quiet|shut\s+up|enough)[.!]?", (c or "").strip().lower()):
        orch.speak("Okay.")  # nothing is running to stop; acknowledge instead of asking the model
        return True
    if re.fullmatch(r"(?:ok(?:ay)?|yes|yeah|yep|yup|sure|alright|all\s+right|fine|go\s+on|go\s+ahead|continue|proceed|no|nope|nah|hmm+|hm+|uh\s*huh|right|cool|great|nice|thanks?|thank\s+you)[.!?\s]*", (c or "").strip().lower()):
        # A lone yes / no / okay with nothing waiting for it. Never search for it ("Yes or YES most often refers to...").
        asked = str(getattr(getattr(orch, "ctx", None), "last_spoken", "") or "").strip().endswith("?")
        word = (c or "").strip().lower()
        if re.match(r"(?:no|nope|nah)\b", word):
            orch.speak("Okay, I won't." if asked else "Okay.")
        elif asked:
            orch.speak("I'm not sure what you're answering. That question has expired, so please say it again.")
        elif re.match(r"(?:thanks?|thank)", word):
            orch.speak("You're welcome.")
        else:
            orch.speak("Okay.")
        return True
    router = getattr(orch, "router", None)
    route = getattr(router, "route", None)
    if callable(route):
        routed_intent, _ = route(c)
        if routed_intent == "code_gen":
            return handle_code_gen(orch, c)
    orch.send_to_ui("STATE", "PROCESSING")
    from core import modes
    sys_p = modes.prompt_for(orch.current_mode)       # Config prompt + the mode's CHARACTER block + how to read slang
    prefs = getattr(orch, "preferences", None)
    if prefs is not None and getattr(Config, "LEARN_PREFERENCES", True):
        try:
            sys_p += prefs.prompt_block(c)                       # what Flexie has learned about this user, only the relevant lines
            from core import coding_profile
            if coding_profile.is_coding_request(c):
                sys_p += coding_profile.block(c)                 # style / tools / stack from earlier projects
            from core.preferences import extract_rules, is_candidate
            if is_candidate(c) and not extract_rules(c):         # unusual phrasing: let the model try, quietly, after we answer
                def _learn_bg(text=c):
                    got = prefs.learn(text, brain=orch.brain, allow_llm=True)
                    if got and hasattr(orch, "send_to_ui"):
                        orch.send_to_ui("NOTIFY", json.dumps({"title": "Remembered", "msg": got[0].text, "type": "info", "duration": 4000}))
                threading.Thread(target=_learn_bg, daemon=True, name="pref-learn").start()
        except Exception as _e:                                  # noqa: BLE001
            logging.debug("preferences skipped: %s: %s", type(_e).__name__, _e)
    try:
        from core.jobs.manager import JobManager
        from core.jobs.models import JobStatus
        jm = JobManager.get_instance()
        latest = jm.get_latest_job()
        if latest and latest.status in (JobStatus.RUNNING, JobStatus.QUEUED, JobStatus.WAITING_USER):
            summary = jm.get_status_summary()
            sys_p += (
                f"\n\n[Active Background Task Context]: {summary.get('message', '')} "
                f"(Job ID: {latest.id}, Title: '{latest.title}', Status: {latest.status.value}, "
                f"Workspace: {latest.workspace_path}). If user asks about the app or background build, "
                f"you are fully aware and running it in the background."
            )
    except Exception as _e:
        logging.debug("[core/handlers/dispatcher.py:162] Swallowed exception: %s: %s", type(_e).__name__, _e)
    # Cross-turn session context for pronoun/follow-up resolution ("that mail", "mail id", "it")
    try:
        ctx_parts = []
        last_resp = getattr(getattr(orch, "ctx", None), "last_response", None)
        if last_resp:
            ctx_parts.append(f"Last response: {str(last_resp)[:500]}")
        last_inbox = getattr(getattr(orch, "email", None), "_last_inbox", None)
        if last_inbox:
            brief_mails = "; ".join(
                f"[{i}] From: {m.get('from', '?')} | Subject: {m.get('subject', '?')}"
                for i, m in enumerate(last_inbox[:3], 1)
            )
            ctx_parts.append(f"Recently fetched emails: {brief_mails}")
        if ctx_parts:
            sys_p += "\n\n[Recent Session Context]:\n" + "\n".join(ctx_parts)
    except Exception as _e:  # noqa: BLE001
        logging.debug("[dispatcher] session context skipped: %s: %s", type(_e).__name__, _e)
    max_tokens = modes.max_tokens_for(orch.current_mode)
    history = _conversation_history(orch, c)
    undone, orch._agent_undone = getattr(orch, "_agent_undone", None), None
    undone = isinstance(undone, str) and undone == str(c).strip().lower()
    if undone:                                      # asked to do something, no usable plan came: heard whole before it is spoken
        sys_p += "\n\nYou have done NOTHING for this message and cannot act here. Never say or imply that anything was done."
    chunks = []
    buffer = ""
    flush_count = 0
    broke_off = False
    from core.feature_ai import feature_scope
    try:
        with feature_scope("general_chat"):
            for chunk in orch.brain.ask_stream(
                c,
                system_override=sys_p,
                use_rag=False,
                max_tokens=max_tokens,
                history=history,
            ):
                chunks.append(chunk)
                buffer += chunk
                if undone:
                    continue
                orch.send_to_ui("PARTIAL", buffer)
                flush_count += 1
                m = re.search(r'[.!?](\s+|$)', buffer)
                if m and (len(buffer[:m.end()].strip().split()) >= 3 or flush_count >= 6):
                    sentence = buffer[:m.end()].strip()
                    if sentence:
                        orch.speak(sentence, record_chat=False)
                    buffer = buffer[m.end():]
                    flush_count = 0
    except Exception as e:  # noqa: BLE001  the connection dropped: keep what arrived and say so
        logging.warning("[dispatcher] the answer broke off: %s: %s", type(e).__name__, e)
        broke_off = True
    response = "".join(chunks)
    if undone:
        from core.agent.loop import claims_done
        if claims_done(response):
            response = buffer = "I couldn't work out how to do that, so I did nothing. Could you say it another way?"
    if not response.strip():
        # Every provider failed or returned nothing: never answer with silence.
        orch.speak("Sorry, I couldn't get an answer from my language model just now. "
                   "Please try again in a moment.")
        return True
    if buffer.strip():
        orch.speak(buffer.strip(), record_chat=False)
    if broke_off:
        orch.speak("Sorry, the connection to my language model dropped, so that answer is incomplete. Ask me again if you "
                   "need the rest.", record_chat=False)
    if orch.current_mode == "hacker" and orch._parse_tool_call(response):
        _record_conversation_response(orch, response)
        return True
    _record_conversation_response(orch, response)
    orch.ctx.update(last_response=response, query=c)
    return True


def _with_assigned_ai(run):
    """Every model call made for an intent uses the AI the user assigned to it (core/feature_ai.py)."""
    @functools.wraps(run)
    def scoped(orch, intent, c, silent):
        from core.feature_ai import feature_scope
        with feature_scope(intent):
            return run(orch, intent, c, silent)
    return scoped


@_with_assigned_ai
def dispatch_intent(orch, intent, c, silent):
    """Runs the intent execution chain. Preserves the historical elif dispatch order."""
    try:
        from core import feature_registry
        handled = feature_registry.dispatch(orch, intent, c)
        if handled is not None:
            return handled
    except Exception as _e:  # noqa: BLE001
        logging.debug("[dispatcher] feature dispatch skipped: %s", _e)
    try:
        if intent in ("artifact_open", "artifact_run", "artifact_edit", "artifact_extend"):
            return handle_artifact_command(orch, f"{intent}:{c}")
        if intent in ("browser_navigate", "youtube") and _YOUTUBE_HOME.fullmatch(c):
            from utils.helpers import open_url_in_chrome
            open_url_in_chrome("https://www.youtube.com")
            orch.speak("Opening YouTube.")
            return True
        # --- PHASE 1 & 3: Capability Registry & Agent Delegation ---
        if handle_capability_delegation(orch, intent, c, silent):
            return True

        # Snap/maximize/minimize keywords take priority over intent-specific handlers
        if intent in _SNAP_INTENTS and _SNAP.search(c):
            return handle_snap(orch, c)

        if intent == "undo":
            return handle_undo(orch, c)
        if intent == "social":
            return handle_social(orch, c)
        if intent == "weather":
            return handle_weather(orch, c)
        if intent == "news":
            return handle_news(orch, c)
        if intent == "alarm":
            return handle_alarm(orch, c)
        if intent == "image_gen":
            return handle_image_gen(orch, c)
        if intent == "pdf":
            return handle_pdf(orch, c)
        if intent == "clipboard_mgr":
            return handle_clipboard_mgr(orch, c)

        if intent == "local_code_search":
            return handle_local_code_search(orch, c, silent)

        if intent == "summarize":
            return handle_summarize(orch, c)
        if intent == "awareness":
            return handle_awareness(orch, c)
        if intent == "memory_system":
            return handle_memory_system(orch, c)
        if intent == "notification":
            return handle_notification(orch, c)
        if intent == "wiki":
            return handle_wiki(orch, c)
        if intent == "jokes":
            return handle_jokes(orch, c)
        if intent == "quotes":
            return handle_quotes(orch, c)
        if intent == "password":
            return handle_password(orch, c)
        if intent == "qr_code":
            return handle_qr(orch, c)
        if intent == "dictionary":
            return handle_dictionary(orch, c)
        if intent == "facts":
            return handle_facts(orch, c)
        if intent == "pomodoro":
            return handle_pomodoro(orch, c)
        if intent == "ip_lookup":
            return handle_ip_lookup(orch, c)
        if intent == "text_tools":
            return handle_text_tools(orch, c)
        if intent == "hash_encoder":
            return handle_hash(orch, c)
        if intent == "json_fmt":
            return handle_json(orch, c)
        if intent == "color_info":
            return handle_color(orch, c)
        if intent == "lorem":
            return handle_lorem(orch, c)
        if intent == "uuid":
            return handle_uuid(orch, c)
        if intent == "tip_calc":
            return handle_tip(orch, c)
        if intent == "body_metrics":
            return handle_body_metrics(orch, c)
        if intent == "age_calc":
            return handle_age(orch, c)
        if intent == "mode":
            return handle_mode(orch, c, silent)
        if intent == "exit":
            return handle_exit(orch)
        if intent == "browser_navigate":
            return handle_browser_navigate(orch, c)
        if intent == "browser_control":
            return handle_browser_control(orch, c)
        if intent == "browser_tabs":
            return handle_browser_tabs(orch, c)
        if intent == "browser_extract":
            return handle_browser_extract(orch, c)
        if intent in (
            "gmail", "check_mail", "inbox",
            "mail_check", "mail_count", "mail_read", "mail_send",
            "mail_reply", "mail_forward", "mail_search", "mail_delete",
            "mail_archive", "mail_mark_read", "mail_draft", "mail_sent",
            "mail_folders", "mail_summarize", "mail_compose", "mail_send_pending",
        ):
            return handle_mail(orch, intent, c)
        if intent == "power":
            return handle_power(orch, c)
        if is_volume_command(c) or (intent == "media" and any(x in c for x in ["louder", "quieter", "sound"])):
            return handle_volume(orch, c, silent)
        if _BRIGHTNESS.search(c) or (intent == "media" and any(x in c for x in ["dim", "bright", "darker"])):
            return handle_brightness(orch, c, silent)
        if intent == "play_youtube":
            return handle_play_youtube(orch, c)
        if intent == "youtube":
            return handle_youtube(orch, c)
        if c.startswith("mode "):
            return handle_mode_prefix(orch, c, silent)
        if intent == "media":
            return handle_media(orch, c)
        if intent == "app_op":
            return handle_app_op(orch, c, silent)
        if intent.startswith("vision_") and intent != "vision_mode":   # vision_mode has its own handler below
            return handle_vision(orch, intent, c)
        if intent == "camera_capture":
            return handle_camera_capture(orch)
        if intent == "file_rename":
            return handle_file_rename(orch, c)
        if intent == "file_delete":
            return handle_file_delete(orch, c)
        if intent == "file_save":
            return handle_file_save(orch, c)
        if intent == "file_op":
            return handle_file_op(orch, c)
        if intent == "save_active":
            return handle_save_active(orch)
        if intent == "auto_save":
            return handle_auto_save(orch, c)
        if intent == "coding_agent":
            from core.handlers.coding_agent import handle_coding_agent
            return handle_coding_agent(orch, c)
        if intent == "chat_app":
            from core.handlers.coding_agent import handle_chat_app
            return handle_chat_app(orch, c)
        if intent in (
            "dev_build", "build_project", "job_status", "job_pause",
            "pause_build", "job_resume", "resume_build", "fix_build", "job_fix",
            "job_cancel", "cancel_build", "job_undo", "undo_last_phase", "job_open",
            "job_launch", "open_project"
        ):
            return handle_job_intent(orch, intent, c)
        if intent == "dev_explain":
            return handle_dev_explain(orch)
        if intent == "knowledge_search":
            return handle_knowledge_search(orch, c)
        if intent == "code_gen":
            return handle_code_gen(orch, c)
        if intent == "research":
            return handle_research(orch, c)
        if intent == "automation":
            return handle_automation(orch, c)
        if intent == "doctor":
            from core.handlers.doctor import handle_doctor
            return handle_doctor(orch, c)
        if intent == "schedule":
            from core.handlers.schedule import handle_schedule
            return handle_schedule(orch, c)
        if intent in ("search", "browser_search"):
            # Situation-aware upgrade: if a browser is already open and user says
            # "search for X" without specifying knowledge lookup, prefer browser search
            if intent == "search":
                ctx = getattr(orch, "ctx", None)
                if ctx and getattr(ctx, "browser_open", False):
                    intent = "browser_search"
            return handle_search(orch, c)
        if intent == "todo_list":
            return handle_todo(orch, c)
        if intent == "remind_me":
            return handle_remind(orch, c)
        if intent == "list_reminders":
            return handle_list_reminders(orch)
        if intent in ("briefing", "daily_briefing"):
            return handle_briefing(orch)
        if intent == "clipboard":
            return handle_clipboard(orch)
        if intent == "comm":
            return handle_comm(orch, c)
        if intent == "voice":
            return handle_voice(orch, c)
        if intent == "flexie_sleep":
            # Same state as the 30 s inactivity timeout: Flexie keeps running and wakes on its name.
            orch.active = False
            ctl = getattr(orch, "controller", None)
            if ctl is not None and hasattr(ctl, "_clear_pending"):
                ctl._clear_pending(reject=True)
            orch.speak("Going to sleep. Say Flexie when you need me.")
            orch.send_to_ui("STATE", "SLEEP")
            return True
        if intent in ("voice_mute", "voice_unmute"):
            from core.voice_mute import mute_seconds
            secs = mute_seconds(c) if intent == "voice_mute" else None
            if secs == 0:
                orch.speak("That's no time at all, so I left my voice on.")      # never "mute forever" by accident
                return True
            orch.set_voice_muted(intent == "voice_mute", seconds=secs)
            return True
        if intent == "intel":
            return handle_intel(orch, c)
        if intent == "calc":
            return handle_calc(orch, c)
        if intent == "convert":
            return handle_convert(orch, c)
        if intent == "status":
            return handle_status(orch, c)
        if intent in ("memory", "memory_search", "take_note"):
            return handle_memory(orch, c)
        if intent == "voice_macro":
            return _run_macro(orch, c, silent)
        if intent == "meeting_mode":
            is_stop = bool(_STOP_WORDS.search(c))
            orch.current_mode = getattr(Config, "DEFAULT_MODE", "professional") if is_stop else "meeting"
            orch.send_to_ui("MODE", orch.current_mode)
            if is_stop:
                notes = getattr(orch, "meeting_notes", [])
                if notes and getattr(orch, "brain", None):
                    summary = orch.brain.ask("Summarize these meeting notes in 3 concise bullet points:\n" + "\n".join(notes[-30:]), use_rag=False)
                    orch.meeting_notes.clear()
                    orch.speak(f"Meeting mode ended. Summary: {summary}")
                else:
                    orch.speak("Meeting mode ended.")
            else:
                if hasattr(orch, "meeting_notes"):
                    orch.meeting_notes.clear()
                orch.speak("Meeting mode enabled. Taking notes silently.")
            return True
        if intent == "dictation_mode":
            is_stop = bool(_STOP_WORDS.search(c))
            orch.dictation_active = not is_stop
            orch.send_to_ui("STATE", "LISTENING" if is_stop else "DICTATION")
            orch.speak("Dictation mode stopped." if is_stop else "Dictation mode enabled. Speak to type into the active window.")
            return True
        if intent == "translate":
            return handle_translate(orch, c)
        if intent == "browser_tab":
            from core.handlers.tab import handle_browser_tab
            return handle_browser_tab(orch, c)
        if intent == "mobile_mode":
            from core.handlers.mobile import handle_mobile_mode
            return handle_mobile_mode(orch, c)
        if intent == "close_web_ui":
            from core.handlers.system import handle_close_web_ui
            return handle_close_web_ui(orch, c)
        if intent == "open_web_ui":
            from core.handlers.system import handle_open_web_ui
            return handle_open_web_ui(orch, c)
        if intent == "run_command":
            from core.handlers.system import handle_run_cmd
            return handle_run_cmd(orch, c)
        if intent == "vision_mode":
            from core.handlers.vision_mode import handle_vision_mode
            return handle_vision_mode(orch, c)
        if intent == "image_download":
            from core.handlers.images import handle_image_download
            return handle_image_download(orch, c)
        return handle_conversational(orch, c)
    except Exception as e:
        if hasattr(orch.logger, "exception"):
            orch.logger.exception(f"Error in {intent}: {e}")
        else:
            orch.logger.error(f"Error in {intent}: {e}")
        return False
