"""Per-feature AI provider, key-slot, and model assignments.

Allows assigning any configured provider + API key slot + model (including local Ollama)
to a workload group (general chat, coding, deep research, vision, mail, 3D...) or any
individual intent/capability. Stored as plain JSON metadata (never stores raw API keys:
keys remain in Flexie's env / vault and are referenced only by ``provider`` + ``key_slot``).
"""
from __future__ import annotations

import contextlib
import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

from utils.config import SUPPORTED_PROVIDERS, Config
from utils.paths import data_file

logger = logging.getLogger("Flexie.FeatureAI")

_LOCK = threading.RLock()
_LOCAL = threading.local()

FEATURE_GROUPS: tuple[dict[str, Any], ...] = (
    {"id": "general_chat", "label": "General Chat & Q&A",
     "summary": "Everyday conversation, general questions, and conversational fallback",
     "intents": ["conversational", "social", "intel"]},
    {"id": "agent_planner", "label": "Agent Loop & Multi-Step Planning",
     "summary": "Reasoning brain for compound commands and step-by-step tool calling",
     "intents": ["agent_planner", "complex", "plan"]},
    {"id": "coding_dev", "label": "Coding, Builds & Explanations",
     "summary": "Code generation, software builds, debugging, and project explanation",
     "intents": ["code_gen", "dev_build", "build_project", "dev_explain", "coding_agent", "job_fix"]},
    {"id": "deep_research", "label": "Research & Web Synthesis",
     "summary": "Multi-source web research, price comparison, and synthesized answers",
     "intents": ["deep_research", "research", "search", "browser_extract"]},
    {"id": "vision_screen", "label": "Screen Vision & Image Analysis",
     "summary": "Reading and analyzing screenshots, UI errors, and images",
     "intents": ["vision_analyze", "vision_mode", "vision_debug"]},
    {"id": "mail_assistant", "label": "Mail Compose, Reply & Summary",
     "summary": "Drafting replies, composing messages, and summarizing inbox mail",
     "intents": ["mail_compose", "mail_reply", "mail_forward", "mail_summarize", "mail_send", "mail_draft"]},
    {"id": "summarize_notes", "label": "Summarization, Notes & Digest",
     "summary": "Summarizing files/URLs, personal notes Q&A, and morning digests",
     "intents": ["summarize", "notes_search", "digest_now", "knowledge_search"]},
    {"id": "model3d", "label": "3D Asset Modeling",
     "summary": "Generating and reviewing 3D part specifications",
     "intents": ["model3d_create", "model3d_edit", "model3d_molecule", "molecule3d"]},
    {"id": "translation", "label": "Translation",
     "summary": "Translating phrases and text across languages",
     "intents": ["translate"]},
)

INTENT_TO_GROUP: dict[str, str] = {
    intent: g["id"]
    for g in FEATURE_GROUPS
    for intent in g["intents"]
}


def routes_path() -> Path:
    override = os.environ.get("FLEXIE_FEATURE_AI_PATH", "").strip()
    return Path(override) if override else Path(data_file("feature_ai_routes.json"))


def _read_raw() -> dict[str, dict[str, Any]]:
    path = routes_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        routes = data.get("routes", data) if isinstance(data, dict) else {}
        return {str(k).lower(): dict(v) for k, v in routes.items() if isinstance(v, dict)}
    except (OSError, ValueError) as e:
        logger.debug("feature_ai read failed: %s", e)
        return {}


def _write_raw(routes: dict[str, dict[str, Any]]) -> bool:
    path = routes_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"routes": routes}, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(tmp, path)
        return True
    except OSError as e:
        logger.warning("feature_ai write failed: %s", e)
        return False


def _valid_provider(pid: str) -> bool:
    return pid in SUPPORTED_PROVIDERS or pid == "ollama"


def valid_feature_id(fid: str) -> bool:
    fid = (fid or "").strip().lower()
    return bool(fid) and len(fid) <= 64 and all(c.isalnum() or c in "_-" for c in fid)


def list_routes() -> dict[str, dict[str, Any]]:
    with _LOCK:
        return _read_raw()


def set_route(feature: str, provider: str, model: str = "", key_slot: int = 1, strict: bool = False) -> tuple[bool, str]:
    """Assign ``(provider, key_slot, model)`` to ``feature``. Returns (ok, error)."""
    fid = (feature or "").strip().lower()
    pid = (provider or "").strip().lower()
    if not valid_feature_id(fid):
        return False, "invalid feature identifier"
    if not _valid_provider(pid):
        return False, f"unknown provider: {pid}"
    try:
        slot = max(1, min(20, int(key_slot or 1)))
    except (TypeError, ValueError):
        slot = 1
    clean_model = (model or "").strip()
    if not clean_model:
        clean_model = Config.OLLAMA_MODEL if pid == "ollama" else (Config.get_model(pid) or "")
    entry = {
        "provider": pid,
        "model": clean_model,
        "key_slot": slot,
        "strict": bool(strict),
    }
    with _LOCK:
        routes = _read_raw()
        routes[fid] = entry
        if not _write_raw(routes):
            return False, "could not persist feature AI routes"
    return True, ""


def delete_route(feature: str) -> bool:
    fid = (feature or "").strip().lower()
    with _LOCK:
        routes = _read_raw()
        if fid not in routes:
            return False
        routes.pop(fid, None)
        return _write_raw(routes)


def clear_all_routes() -> bool:
    with _LOCK:
        return _write_raw({})


def current_feature() -> str | None:
    stack = getattr(_LOCAL, "stack", None)
    return stack[-1] if stack else None


@contextlib.contextmanager
def feature_scope(feature: str | None):
    """Bind the active feature/intent name on the current thread for Brain calls."""
    fid = (feature or "").strip().lower()
    if not fid:
        yield
        return
    stack = getattr(_LOCAL, "stack", None)
    if stack is None:
        stack = []
        _LOCAL.stack = stack
    stack.append(fid)
    try:
        yield
    finally:
        if stack:
            stack.pop()


def resolve_for(feature: str | None = None) -> dict[str, Any] | None:
    """Resolve explicit assignment for ``feature`` (or thread-local scope). Exact intent beats group."""
    fid = (feature or current_feature() or "").strip().lower()
    if not fid:
        return None
    with _LOCK:
        routes = _read_raw()
    if fid in routes:
        return dict(routes[fid], matched_scope=fid)
    grp = INTENT_TO_GROUP.get(fid)
    if grp and grp in routes:
        return dict(routes[grp], matched_scope=grp)
    return None


def features_catalog() -> list[dict[str, Any]]:
    """Return selectable feature groups and capabilities for the UI."""
    items = [
        {"id": g["id"], "label": g["label"], "summary": g["summary"], "kind": "group", "intents": list(g["intents"])}
        for g in FEATURE_GROUPS
    ]
    seen = {g["id"] for g in FEATURE_GROUPS}
    try:
        from core.agent import catalogue as cat
        for c in cat._all_caps():
            if not c.online and c.intent not in ("knowledge_search", "memory_system", "research"):
                continue
            if c.intent in seen or c.intent in cat.ALIASES or c.intent in cat.INTERNAL:
                continue
            seen.add(c.intent)
            items.append({
                "id": c.intent,
                "label": c.intent.replace("_", " ").title(),
                "summary": c.summary,
                "kind": "intent",
                "group": INTENT_TO_GROUP.get(c.intent, ""),
            })
    except Exception as e:
        logger.debug("catalogue load skipped in feature_ai: %s", e)
    return items


def snapshot() -> dict[str, Any]:
    return {
        "routes": list_routes(),
        "catalog": features_catalog(),
    }
