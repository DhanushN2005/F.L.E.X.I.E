"""Messages from the web UI and the legacy UDP clients (settings, keys, dashboard, jobs), as a part of FlexieOrchestrator.

Every packet is authenticated with the per-run token before anything reads it; plain text is queued as a command.
"""
import json
import logging
import threading
import time

from engines.system import SystemCtrl
from utils.config import Config


class UiMessages:
    def _network_loop(self):
        """Handle incoming commands from UDP (Legacy/Simple) or WebUI."""
        import select
        while True:
            try:
                # Use select to wait for socket data with timeout to reduce idle CPU cycles
                ready = select.select([self._udp_in], [], [], 2.0)
                if ready[0]:
                    data, _ = self._udp_in.recvfrom(65535)
                    raw = data.decode('utf-8').strip()
                    if not raw:
                        continue
                    # Authenticate: reject anything without the per-run token.
                    from utils.udp_auth import unpack as _udp_unpack
                    msg = _udp_unpack(raw)
                    if msg is None:
                        self._note_auth_rejection()
                        continue
                    msg = msg.strip()
                    if not msg:
                        continue

                    if msg == "wake up":
                        self.active = True
                        self.speak("Ready.")
                    elif msg == "RELOAD_BRAIN":
                        try:
                            self.brain.reload_providers()
                            self.logger.info("Brain reloaded via UI (RELOAD_BRAIN)")
                            self.send_to_ui("SAY", "✅ Brain reloaded — new AI keys & models are live. Try asking something!")
                            self.speak("AI providers reloaded. New keys and models are now active.")
                        except Exception as e:
                            self.logger.error(f"Brain reload failed: {e}")
                            self.send_to_ui("SAY", f"⚠️ Reload failed: {e}")
                    elif msg.startswith("RELOAD_BRAIN:"):
                        # Direct key/model update: RELOAD_BRAIN:provider:key or RELOAD_BRAIN:model:provider:model
                        try:
                            payload = msg.split(":", 1)[1]
                            if payload.startswith("model:"):
                                _, prov, model = payload.split(":", 2)
                                from utils.config import Config as C
                                C.set_model(prov.strip(), model.strip())
                                self.brain.reload_providers()
                            else:
                                prov, key = payload.split(":", 1)
                                from utils.config import Config as C
                                C.set_api_key(prov.strip(), key.strip())
                                self.brain.reload_providers()
                            self.send_to_ui("SAY", "✅ Updated and reloaded.")
                        except Exception as e:
                            self.logger.error(f"RELOAD_BRAIN payload error: {e}")
                    elif msg.startswith("SET_API_KEY:"):
                        # SET_API_KEY:provider:sk-xxx  (from web UI)
                        try:
                            _, prov, key = msg.split(":", 2)
                            from utils.config import Config as C
                            C.set_api_key(prov.strip(), key.strip())
                            self.brain.reload_providers()
                            self.send_to_ui("SAY", f"✅ {prov} key saved. Brain reloaded.")
                            self.speak(f"{prov} key updated.")
                        except Exception as e:
                            self.logger.error(f"SET_API_KEY error: {e}")
                    elif msg.startswith("SET_MODEL:"):
                        # SET_MODEL:provider:model_name
                        try:
                            _, prov, model = msg.split(":", 2)
                            from utils.config import Config as C
                            C.set_model(prov.strip(), model.strip())
                            self.brain.reload_providers()
                            self.send_to_ui("SAY", f"✅ {prov} model set to {model}.")
                        except Exception as e:
                            self.logger.error(f"SET_MODEL error: {e}")
                    elif msg.startswith("SET_ACTIVE_PROVIDER:"):
                        try:
                            prov = msg.split(":", 1)[1].strip().lower()
                            from utils.config import Config as C
                            C.set_active_provider(prov)
                            self.brain.reload_providers()
                            self.send_to_ui("SAY", f"✅ Active provider: {prov}")
                            if prov == "ollama":
                                self._start_ollama_async()
                        except Exception as e:
                            self.logger.error(f"SET_ACTIVE_PROVIDER error: {e}")
                    elif msg.startswith("mode:"): # UI / voice mode change
                        mode = msg.split(":")[1].strip().lower()
                        if mode in Config.MODES:
                            self.current_mode = mode
                            self.send_to_ui("MODE", mode)
                            self.logger.info(f"Mode switched via UDP: {self.current_mode}")
                        else:
                            self.logger.info(f"Mode switch ignored (unknown): {mode}")
                    elif msg.startswith("SET_VOLUME:"): # UI Slider
                        try:
                            v = int(msg.split(":")[1])
                            SystemCtrl.set_volume(v)
                        except Exception as _e:
                            logging.debug("[core/orchestrator.py:1008] Swallowed exception: %s: %s", type(_e).__name__, _e)
                    elif msg.startswith("SET_BRIGHTNESS:"): # UI Slider
                        try:
                            v = int(msg.split(":")[1])
                            SystemCtrl.set_brightness(v)
                        except Exception as _e:
                            logging.debug("[core/orchestrator.py:1006] Swallowed exception: %s: %s", type(_e).__name__, _e)
                    elif msg.startswith("DEEP_SEARCH:"):
                        # PyQt spotlight "?query" → full web research (the UI used
                        # to send this prefix verbatim, so the LLM received the
                        # literal string "DEEP_SEARCH:…" instead of researching).
                        query = msg.split(":", 1)[1].strip()
                        if query:
                            self.cmd_queue.put(f"research {query}")
                    elif msg == "MAIL_COUNT":
                        # Silent mail-count probe from the desktop UI badge; never speak.
                        try:
                            if hasattr(self, "email") and self.email:
                                _r = self.email.get_email_count()
                                self.send_to_ui("MAIL_COUNT", str(_r.get("unread", 0)))
                        except Exception as _e:
                            logging.debug("[orchestrator:mail_count] %s", _e)
                    elif msg in ("STOP", "CANCEL", "stop", "cancel"):
                        self.interrupt("stop (ui)", explicit=True)
                    elif msg in ("CONFIRM", "confirm", "APPROVE", "approve") or msg.startswith(("CONFIRM:", "APPROVE:")):
                        req_id = msg.split(":", 1)[1].strip() if ":" in msg else None
                        handled = False
                        if self._controller_pending():
                            pending_id = getattr(self.controller, "pending_request_id", None)
                            if req_id and pending_id and req_id != pending_id:
                                self.logger.info("[APPROVAL] ignored a stale approval (id mismatch)")
                            else:
                                self.cmd_queue.put("confirm")   # the controller runs the command it was holding
                                handled = True
                        elif getattr(self, 'permission_system', None):
                            handled = self.permission_system.approve_request(req_id)
                            if handled:
                                self.speak("Action approved.")
                        if handled:
                            self.send_to_ui("APPROVAL_RESOLVED", "approved")
                    elif msg.startswith(("REJECT:", "DENY:")):
                        req_id = msg.split(":", 1)[1].strip()
                        if self._controller_pending():
                            self.cmd_queue.put("cancel")
                        else:
                            if getattr(self, 'permission_system', None):
                                self.permission_system.reject_request(req_id)
                            self.speak("Action rejected.")
                        self.send_to_ui("APPROVAL_RESOLVED", "rejected")
                    elif msg == "GET_PREFS":
                        self._prefs_sent_at = 0.0
                        self._push_prefs()
                    elif msg.startswith("DELETE_PREF:"):
                        try:
                            self.preferences.delete(int(msg.split(":", 1)[1]))
                        except (ValueError, TypeError):
                            pass
                        self._prefs_sent_at = 0.0
                        self._push_prefs()
                    elif msg == "CLEAR_PREFS":
                        self.preferences.clear()
                        self._prefs_sent_at = 0.0
                        self._push_prefs()
                    elif msg == "GET_LEARNING":
                        self._learning_sent_at = 0.0
                        self._push_learning()
                    elif msg.startswith("DELETE_LEARNING:") and getattr(self, "learning", None) is not None:
                        try:
                            _, table, rid = msg.split(":", 2)
                            self.learning.delete(table, int(rid))
                        except (ValueError, TypeError):
                            pass
                        self._learning_sent_at = 0.0
                        self._push_learning()
                    elif msg == "CLEAR_LEARNING" and getattr(self, "learning", None) is not None:
                        self.learning.forget_all()
                        self._learning_sent_at = 0.0
                        self._push_learning()
                    elif msg.startswith("SET_LEARNING:"):
                        try:
                            from core.learning import policy as _lp
                            _lp.set_mode(msg.split(":", 1)[1])
                        except ValueError:
                            pass
                        self._learning_sent_at = 0.0
                        self._push_learning()
                    elif msg in ("PTT:start", "PTT:stop"):
                        self._push_to_talk(msg.endswith("start"))
                    elif msg.startswith("CHAT_FILE:"):
                        try:
                            from core import ui_actions as _ua
                            _ua.run_chat_file(self, json.loads(msg.split(":", 1)[1]))
                        except (ValueError, TypeError, AttributeError) as e:
                            self.logger.warning("Bad CHAT_FILE message: %s", e)
                    elif msg.startswith(("FILE_ACT:", "SNIP_ASK:")):
                        try:
                            from core import ui_actions as _ua
                            data = json.loads(msg.split(":", 1)[1])
                            if msg.startswith("FILE_ACT:"):
                                _ua.run_file_action(self, str(data.get("path", "")), str(data.get("action", "")),
                                                    str(data.get("query", "")))
                            else:
                                _ua.run_snip_question(self, str(data.get("path", "")), str(data.get("question", "")))
                        except (ValueError, TypeError) as e:
                            self.logger.warning("Bad %s message: %s", msg.split(":", 1)[0], e)
                    elif msg.startswith("CTX_FORGET:"):
                        from core import ui_actions as _ua
                        _ua.forget_context(self, msg.split(":", 1)[1])
                        self._ctx_sent_at = 0.0
                        self._push_context()
                    elif msg == "GET_CONTEXT":
                        self._ctx_sent_at = 0.0
                        self._push_context()
                    elif msg == "GET_SETTINGS":
                        # Web dashboard settings dialog: masked key hints, models, active provider
                        try:
                            from core.settings_service import snapshot
                            self.send_to_ui("SETTINGS", json.dumps(snapshot()))
                        except Exception as e:
                            self.logger.error("GET_SETTINGS failed: %s", type(e).__name__)
                    elif msg.startswith("SAVE_SETTINGS:"):
                        # Never log this message or its parts: it carries API keys.
                        try:
                            from core.settings_service import apply as _apply_settings
                            _payload = json.loads(msg.split(":", 1)[1])
                            changed, problems = _apply_settings(_payload)
                            if changed:
                                self.brain.reload_providers()           # keys, models, routing: live, no restart
                                if str(getattr(Config, "ACTIVE_PROVIDER", "")).lower() == "ollama":
                                    self._start_ollama_async()
                                from core.settings_service import ORB_STYLES, orb_style
                                if isinstance(_payload, dict) and _payload.get("orb_style") in ORB_STYLES:
                                    self.send_to_ui("ORB_STYLE", orb_style())   # the floating orb swaps style in place
                            self.send_to_ui("SETTINGS_SAVED", json.dumps({"changed": changed, "problems": problems}))
                        except Exception as e:
                            self.logger.error("SAVE_SETTINGS failed: %s", type(e).__name__)
                            self.send_to_ui("SETTINGS_SAVED", json.dumps({"changed": 0, "problems": ["settings could not be saved"]}))
                    elif msg == "OLLAMA_CHECK" or msg.startswith("OLLAMA_CHECK:"):
                        # Dashboard "Test connection": list the models installed on that Ollama server (read-only)
                        def _check(url=msg.split(":", 1)[1] if ":" in msg else None):
                            try:
                                from core.settings_service import check_ollama
                                self.send_to_ui("OLLAMA_STATUS", json.dumps(check_ollama(url)))
                            except Exception as e:  # noqa: BLE001
                                self.send_to_ui("OLLAMA_STATUS", json.dumps({"ok": False, "models": [], "error": type(e).__name__}))
                        threading.Thread(target=_check, daemon=True, name="ollama-check").start()
                    elif msg.startswith("PROVIDER_TEST:"):
                        # Dashboard "Test connection" on one AI provider: string id or JSON {id, model, key_slot, api_key, base_url}
                        def _ptest(raw_arg=msg.split(":", 1)[1].strip()):
                            pid = raw_arg[:30]
                            extra = {}
                            if raw_arg.startswith("{"):
                                try:
                                    d = json.loads(raw_arg)
                                    pid = str(d.get("id", ""))[:30]
                                    extra = {
                                        "model": d.get("model"),
                                        "key_slot": d.get("key_slot"),
                                        "api_key": d.get("api_key"),
                                        "base_url": d.get("base_url"),
                                    }
                                except ValueError:
                                    pass
                            try:
                                from core.settings_service import test_provider
                                self.send_to_ui("PROVIDER_TEST", json.dumps(test_provider(self.brain, pid, **extra)))
                            except Exception as e:  # noqa: BLE001
                                self.send_to_ui("PROVIDER_TEST", json.dumps({"id": pid, "ok": False, "status": "failed", "error": type(e).__name__}))
                        threading.Thread(target=_ptest, daemon=True, name="provider-test").start()
                    elif msg.startswith("AI_CHECK_MODELS:"):
                        def _mcheck(raw_arg=msg.split(":", 1)[1].strip()):
                            pid = ""
                            try:
                                d = json.loads(raw_arg)
                                pid = str(d.get("id", ""))[:30]
                                from core.settings_service import check_provider_models
                                res = check_provider_models(
                                    pid,
                                    api_key=d.get("api_key"),
                                    base_url=d.get("base_url"),
                                    key_slot=int(d.get("key_slot") or 1),
                                )
                                self.send_to_ui("AI_MODELS_LIST", json.dumps(res))
                            except Exception as e:  # noqa: BLE001
                                self.send_to_ui("AI_MODELS_LIST", json.dumps({"ok": False, "provider": pid, "models": [], "error": type(e).__name__}))
                        threading.Thread(target=_mcheck, daemon=True, name="ai-check-models").start()
                    elif msg.startswith("FEATURE_AI_SAVE:"):
                        try:
                            from core.settings_service import apply as _apply_settings
                            from core.settings_service import snapshot
                            d = json.loads(msg.split(":", 1)[1])
                            changed, problems = _apply_settings(d)
                            if changed:
                                self.brain.reload_providers()
                            self.send_to_ui("FEATURE_AI_SAVED", json.dumps({"changed": changed, "problems": problems}))
                            self.send_to_ui("SETTINGS", json.dumps(snapshot()))
                        except Exception as e:  # noqa: BLE001
                            self.send_to_ui("FEATURE_AI_SAVED", json.dumps({"changed": 0, "problems": [type(e).__name__]}))
                    elif msg.startswith("FEATURE_AI_DELETE:"):
                        try:
                            from core import feature_ai
                            from core.settings_service import snapshot
                            fid = msg.split(":", 1)[1].strip()
                            ok = feature_ai.delete_route(fid)
                            if ok:
                                self.brain.invalidate_cache()
                            self.send_to_ui("FEATURE_AI_SAVED", json.dumps({"changed": 1 if ok else 0, "problems": [] if ok else ["route not found"]}))
                            self.send_to_ui("SETTINGS", json.dumps(snapshot()))
                        except Exception as e:  # noqa: BLE001
                            self.send_to_ui("FEATURE_AI_SAVED", json.dumps({"changed": 0, "problems": [type(e).__name__]}))
                    elif msg.startswith("VOICE_MUTE:"):          # popup / dashboard: VOICE_MUTE:1, :0, :toggle, :1:300
                        parts = msg.split(":")[1:]
                        arg = parts[0].strip().lower()
                        want = (not self.voice_muted) if arg == "toggle" else arg in ("1", "on", "true")
                        try:
                            secs = float(parts[1]) if want and len(parts) > 1 and parts[1].strip() else None
                        except ValueError:
                            secs = None
                        self.set_voice_muted(want, seconds=secs)
                    elif msg.startswith("DASH_ACT:"):           # dashboard page actions (memory, routines)
                        try:
                            from core import dashboard_data as _dd
                            act = json.loads(msg.split(":", 1)[1])
                            kind = str(act.get("act", ""))
                            if kind == "memory_edit":
                                ok, note = _dd.memory_edit(self, str(act.get("key", "")), str(act.get("value", "")))
                            elif kind == "memory_delete":
                                ok, note = _dd.memory_delete(self, str(act.get("key", "")))
                            elif kind == "routine_save":
                                ok, note = _dd.routine_save(self, str(act.get("name", "")), list(act.get("steps") or []))
                            elif kind == "routine_delete":
                                ok, note = _dd.routine_delete(self, str(act.get("name", "")))
                            elif kind in ("job_resume", "job_fix", "agent_continue"):
                                ok, note = getattr(_dd, kind)(self, str(act.get("id", "")))
                            elif kind == "routine_run":
                                self.cmd_queue.put(f"run routine {str(act.get('name', ''))[:40]}")
                                ok, note = True, "Running it."
                            else:
                                ok, note = False, "Unknown action."
                        except Exception as e:  # noqa: BLE001
                            ok, note, kind = False, f"Failed: {type(e).__name__}", "?"
                        self.send_to_ui("DASH_ACT_RESULT", json.dumps({"act": kind, "ok": ok, "note": note}))
                    elif msg == "GET_VOICE_MUTE":
                        until = int(getattr(self, "voice_muted_until", 0) or 0)
                        self.send_to_ui("VOICE_MUTED", (f"1:{until}" if until else "1") if self.voice_muted else "0")
                    elif msg == "GET_FEATURES":
                        try:
                            from core.capability_answers import features_payload
                            self.send_to_ui("FEATURES", json.dumps(features_payload()))
                        except Exception as e:  # noqa: BLE001
                            self.logger.error("GET_FEATURES failed: %s", type(e).__name__)
                    else:
                        # New UI sends direct commands like "volume 50" or "mode hacker"
                        self._drop_stale_speech()    # typed command: stop reading out the previous reply
                        self.cmd_queue.put(msg)
            except Exception as e:
                logging.debug("[core/orchestrator.py:1015] Swallowed exception: %s: %s", type(e).__name__, e)
                time.sleep(0.1)
