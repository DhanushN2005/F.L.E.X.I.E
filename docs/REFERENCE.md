# Flexie reference

Detailed tables moved out of the main [README](../README.md).

- [All Voice/Text Commands](#all-voicetext-commands)
- [Configuration](#configuration)
- [REST & SSE API](#rest--sse-api)
- [Web Dashboard](#web-dashboard)
- [3D Modelling and Molecules](#3d-modelling-and-molecules)
- [MCP Integration](#mcp-integration)
- [External Coding Agents (Claude Code, Antigravity) and Web Chat Apps](#external-coding-agents-claude-code-antigravity-and-web-chat-apps)
- [Autonomous Dev Assistant](#autonomous-dev-assistant)
- [Two modes: normal and interactive](#two-modes-normal-and-interactive)
- [Jobs of several steps](#jobs-of-several-steps)
- [Limitations](#limitations)
- [Ports](#ports)
- [Licences of parts](#licences-of-parts)

## All Voice/Text Commands

**Covered by the 158-case routing eval (`python -m evals.run`, 100%) and `tests/test_router.py`:**

| Category | Example Commands | Intent |
|---|---|---|
| **Social** | `hello`, `hey flexie`, `how are you` | `social` |
| **Voice** | `test voice`, `start dictation` | `voice`/`dictation_mode` |
| **Weather** | `what is the weather`, `weather in chennai` | `weather` |
| **News** | `tell me the news` | `news` |
| **Alarm/Timer** | `set alarm for 7am`, `set timer for 5 minutes`, `what is the time` | `alarm` |
| **Translate** | `translate hello to spanish` | `translate` |
| **Reminders** | `remind me to buy milk`, `list reminders` | `remind_me`/`list_reminders` |
| **Notify** | `notify me at 5pm` | `notification` |
| **Files** | `save file to downloads`, `create folder test`, `organize desktop` | `file_save`/`file_op` |
| **Apps** | `open notepad`, `open chrome` | `app_op` |
| **Browser** | `open website google.com`, `search for cats` | `browser_navigate`/`search` |
| **YouTube** | `play song on youtube`, `next video` | `play_youtube`/`youtube` |
| **Vision** | `analyze screen`, `take screenshot` | `vision_analyze`/`vision_capture` |
| **Local Code** | `search my code for router`, `find function handle_command` | `local_code_search` |
| **Code Gen** | `tell me binary search code and save to downloads`, `generate python code for sorting` | `code_gen` |
| **Research** | `what is photosynthesis and save to downloads`, `research ai` | `research` |
| **Automation** | `schedule check gmail daily at 9am`, `list automations` | `automation` |
| **Gmail** | `check gmail`, `send email to test@gmail.com` | `gmail`/`comm` |
| **Memory** | `remember my name is Dhanush`, `what do you remember` | `memory`/`memory_system` |
| **Awareness / self** | `who are you`, `what model are you using`, `what did you just do`, `why did that fail`, `are you listening`, `what do you remember about me`, `what can't you do` | `awareness` |
| **Vision mode (removed)** | `open vision mode`, `start the orb`, `close vision mode` (answer: it was removed) | `vision_mode` |
| **Screen** | `check my screen`, `summarize my screen`, `analyze my screen`, `read my screen` | `vision_analyze` |
| **Images** | `download 5 images of cats`, `download images from <url>` | `image_download` |
| **Chrome** | `open chrome and search for cats`, `close the chrome that you opened` | `app_op` |
| **Dismiss / undo** | `skip that`, `never mind` (instant "Okay."); `wrong`, `undo that` | `conversational` / `undo` |
| **Image** | `generate image of cat`, `draw a picture` | `image_gen` |
| **PDF** | `read pdf`, `summarize pdf` | `pdf` |
| **Clipboard** | `copy this`, `paste it`, `paste the result` | `clipboard_mgr` |
| **Wiki** | `wikipedia python` | `wiki` |
| **Jokes/Quotes** | `tell me a joke`, `give me a quote` | `jokes`/`quotes` |
| **Password/QR** | `generate password`, `generate qr code for google.com` | `password`/`qr_code` |
| **Dictionary** | `define serendipity` | `dictionary` |
| **Facts** | `tell me a fact` | `facts` |
| **Pomodoro** | `start pomodoro` | `pomodoro` |
| **IP** | `what is my ip` | `ip_lookup` |
| **Text Tools** | `count words`, `reverse text` | `text_tools` |
| **Hash** | `hash this text`, `encode base64` | `hash_encoder` |
| **JSON** | `format json` | `json_fmt` |
| **Color/Lorem/UUID** | `random color`, `generate lorem ipsum`, `generate uuid` | `color_info`/`lorem`/`uuid` |
| **Tip/BMI/Age** | `calculate tip for 100`, `calculate bmi`, `how old am i` | `tip_calc`/`body_metrics`/`age_calc` |

**Multi-step planning (new):**
```
open notepad and create binary search code and save to downloads  # 3 steps via DAG, all executed
tell me binary search code and save to downloads  # single code_gen, not split
```

### Complete Feature List (96 Intents, 43 Engines, 49 Handler Modules)

**The 96 trigger-table intents in `core/router.py` (the first 90 are listed; the job-control intents follow the table):**

| # | Intent | Trigger Example | Handler | Category |
|---:|--------|---------|---------------|----------|
| 1 | `undo` | `undo`, `revert` | `handlers/system.py:10` | System |
| 2 | `voice_macro` | `start coding mode` | `handlers/system.py:178` | System |
| 3 | `daily_briefing` | `good morning flexie` | `handlers/dev.py:handle_briefing` | System |
| 4 | `meeting_mode` | `start meeting mode` | `handlers/system.py` | System |
| 5 | `dictation_mode` | `start dictation` | `handlers/system.py` | Voice |
| 6 | `take_note` | `take a note` | `controller.py:147` VectorStore | Memory |
| 7 | `memory_search` | `search memory` | `controller.py:157` | Memory |
| 8 | `exit` | `exit`, `quit` | `handlers/system.py:41` | System |
| 9 | `browser_control` | `click on login` | `handlers/browser.py:13` `engines/browser.py` | Browser |
| 10 | `browser_tabs` | `new tab`, `close tab` | `handlers/browser.py:39` | Browser |
| 11 | `browser_extract` | `summarize page`, `extract links` | `handlers/browser.py:60` | Browser |
| 12 | `play_youtube` | `play song on youtube` | `handlers/media.py:handle_play_youtube` `engines/browser.py` | Media |
| 13 | `gmail` | `check gmail`, `read emails` | `handlers/browser.py:72` `engines/email_engine.py:31` | Communication |
| 14 | `github` | `open github` | `handlers/browser.py` | Dev |
| 15 | `mode` | `change mode to hacker` | `handlers/system.py:26` `Config.MODES` | System |
| 16 | `power` | `shutdown pc`, `lock screen` | `handlers/system.py:50` `engines/system.py` | System |
| 17 | `browser_navigate` | `open website google.com` | `handlers/browser.py:4` | Browser |
| 18 | `youtube` | `next video`, `pause video` | `handlers/media.py` | Media |
| 19 | `browser_search` | `search in chrome` | `handlers/search.py:7` | Browser |
| 20 | `multi_tab_research` | `research latest`, `deep dive` | `handlers/browser.py` DAG | Browser |
| 21 | `remind_me` | `remind me to buy milk` | `handlers/reminders.py` | Productivity |
| 22 | `list_reminders` | `list reminders` | `handlers/reminders.py` | Productivity |
| 23 | `media` | `volume 50`, `brightness 70` | `handlers/system.py:96` | System |
| 24 | `app_op` | `open notepad`, `open chrome` | `handlers/system.py:120` `engines/files.py:60` | System |
| 25 | `vision_analyze` | `analyze screen` | `handlers/vision.py` `engines/vision.py` | Vision |
| 26 | `vision_debug` | `debug screen` | `engines/developer.py:86` | Vision |
| 27 | `vision_read` | `read screen` | `handlers/vision.py` | Vision |
| 28 | `vision_capture` | `take screenshot` | `handlers/vision.py` | Vision |
| 29 | `camera_capture` | `open camera` | `handlers/vision.py` | Vision |
| 30 | `vision_show` | `show screen` | `handlers/vision.py` | Vision |
| 31 | `vision_manage` | `manage vision` | `handlers/vision.py` | Vision |
| 32 | `dev_explain` | `explain project` | `engines/developer.py:108` | Dev |
| 33 | `repo_analyzer` | `analyze repository` | `engines/developer.py:130` | Dev |
| 34 | `project_explainer` | `explain project` | `engines/developer.py:148` | Dev |
| 35 | `bug_hunter` | `audit repository` | `engines/developer.py:156` | Dev |
| 36 | `test_generator` | `generate tests` | `engines/developer.py:177` | Dev |
| 37 | `sdd_build` | `build project` | `engines/developer.py:205` | Dev |
| 38 | `file_rename` | `rename file a to b` | `handlers/files.py:5` | Files |
| 39 | `file_delete` | `delete file test.txt` | `handlers/files.py:10` | Files |
| 40 | `file_save` | `save file to downloads` | `handlers/files.py:19` `handlers/code_gen.py` | Files |
| 41 | `file_op` | `create folder test`, `organize desktop` | `handlers/files.py:24` | Files |
| 42 | `knowledge_search` | `search my files for notes` | `handlers/files.py` `engines/knowledge.py` | Knowledge |
| 43 | `intel` | `what should i do` | `handlers/dev.py:handle_intel` | Intelligence |
| 44 | `briefing` | `daily briefing` | `handlers/dev.py:handle_briefing` | Intelligence |
| 45 | `clipboard` | `analyze clipboard` | `handlers/dev.py:handle_clipboard` | Intelligence |
| 46 | `auto_save` | `start auto save` | `handlers/system.py:153` | System |
| 47 | `save_active` | `save this file` | `handlers/system.py:146` | System |
| 48 | `dev_build` | `build a website` | `engines/developer.py:205` | Dev |
| 49 | `dev` | `run python script` | `engines/developer.py:65` | Dev |
| 50 | `comm` | `send email to test@gmail.com` | `handlers/system.py:163` | Communication |
| 51 | `voice` | `test voice`, `can you hear me` | `handlers/system.py:178` `interface/voice.py` | Voice |
| 52 | `social` | `hello`, `hey flexie` | `handlers/dispatcher.py:76` | Social |
| 53 | `search` | `search for cats` | `handlers/search.py:7` DuckDuckGo | Search |
| 54 | `calc` | `calculate 5 plus 5` | `handlers/tools.py:handle_calc` | Tools |
| 55 | `convert` | `convert 5 km to miles` | `handlers/converter.py` | Tools |
| 56 | `translate` | `translate hello to spanish` | `handlers/tools.py:handle_translate` | Tools |
| 57 | `status` | `check battery`, `cpu status` | `handlers/tools.py:handle_status` | System |
| 58 | `memory` | `remember my name is Dhanush` | `handlers/tools.py:handle_memory` `engines/memory.py` | Memory |
| 59 | `weather` | `weather in chennai` | `handlers/weather.py` `engines/weather.py` | Free Plugin |
| 60 | `image_gen` | `generate image of cat` | `handlers/image_gen.py` `engines/image_gen.py` | Free Plugin |
| 61 | `news` | `tell me the news` | `handlers/news.py` `engines/news.py` | Free Plugin |
| 62 | `alarm` | `set alarm for 7am`, `what is the time` | `handlers/alarm.py` `engines/alarm.py` | Free Plugin |
| 63 | `pdf` | `read pdf`, `summarize pdf` | `handlers/pdf.py` `engines/pdf_reader.py` | Free Plugin |
| 64 | `clipboard_mgr` | `copy this`, `paste it` | `handlers/clipboard_mgr.py` | Free Plugin |
| 65 | `local_code_search` | `search my code for router` | `handlers/code_search.py` `engines/code_search.py` | Dev |
| 66 | `summarize` | `summarize this` | `handlers/summarize.py` | Free Plugin |
| 67 | `awareness` | `who are you` | `handlers/awareness.py` `engines/self_awareness.py` | Intelligence |
| 68 | `memory_system` | `what do you remember` | `handlers/memory_system.py` `engines/memory_system.py` | Memory |
| 69 | `notification` | `notify me at 5pm` | `handlers/notification.py` | Productivity |
| 70 | `wiki` | `wikipedia python` | `handlers/wiki.py` `engines/wiki.py` | Free Plugin |
| 71 | `jokes` | `tell me a joke` | `handlers/jokes.py` | Free Plugin |
| 72 | `quotes` | `give me a quote` | `handlers/quotes.py` | Free Plugin |
| 73 | `password` | `generate password` | `handlers/password.py` | Free Plugin |
| 74 | `qr_code` | `generate qr code for google.com` | `handlers/qrcode.py` | Free Plugin |
| 75 | `dictionary` | `define serendipity` | `handlers/dictionary.py` | Free Plugin |
| 76 | `facts` | `tell me a fact` | `handlers/facts.py` | Free Plugin |
| 77 | `pomodoro` | `start pomodoro` | `handlers/pomodoro.py` | Free Plugin |
| 78 | `ip_lookup` | `what is my ip` | `handlers/ip_lookup.py` | Free Plugin |
| 79 | `text_tools` | `count words`, `reverse text` | `handlers/text_tools.py` | Free Plugin |
| 80 | `hash_encoder` | `hash this text`, `encode base64` | `handlers/hash_encoder.py` | Free Plugin |
| 81 | `json_fmt` | `format json` | `handlers/json_fmt.py` | Free Plugin |
| 82 | `color_info` | `random color` | `handlers/color_info.py` | Free Plugin |
| 83 | `lorem` | `generate lorem ipsum` | `handlers/lorem.py` | Free Plugin |
| 84 | `uuid` | `generate uuid` | `handlers/uuid.py` | Free Plugin |
| 85 | `tip_calc` | `calculate tip for 100` | `handlers/tip.py` | Free Plugin |
| 86 | `body_metrics` | `calculate bmi` | `handlers/body_metrics.py` | Free Plugin |
| 87 | `age_calc` | `how old am i` | `handlers/age.py` | Free Plugin |
| 88 | `code_gen` | `tell me binary search code and save to downloads` | `handlers/code_gen.py` | Dev |
| 89 | `research` | `what is photosynthesis and save to downloads` | `handlers/research.py` | Intelligence |
| 90 | `automation` | `schedule check gmail daily at 9am` | `handlers/automation.py` `engines/automation.py` | Automation |
| 91 | `job_status` | `how is the build going` | `core/jobs/handler.py` | Dev Jobs |
| 92 | `job_pause` | `pause the build` | `core/jobs/handler.py` | Dev Jobs |
| 93 | `job_resume` | `resume the build` | `core/jobs/handler.py` | Dev Jobs |
| 94 | `job_cancel` | `cancel the build` | `core/jobs/handler.py` | Dev Jobs |
| 95 | `job_undo` | `undo last phase` | `core/jobs/handler.py` | Dev Jobs |

**Intents produced only by `NL_OVERRIDES` (regex phrasing rules, 197 of them):** `image_download`, `vision_mode`, `todo_list`, `mail_check/read/send/reply/forward/search/summarize/count/delete/archive/draft/folders/mark_read/sent/compose`, `job_fix`, `job_open`, `build_project`, `open_web_ui`, `run_command`, and `conversational` (for dismissals such as "skip that"). Questions about Flexie itself, "open chrome and search …", screen requests and "vision mode" are matched here first.

**43 engine modules `engines/`:** `age_calc`, `alarm`, `automation`, `body_metrics`, `browser`, `clipboard_mgr`, `code_search`, `color_info`, `developer`, `dictionary`, `email_engine`, `facts`, `files`, `hash_encoder`, `image_downloader`, `image_gen`, `intelligence`, `ip_lookup`, `jokes`, `json_formatter`, `knowledge`, `long_term_memory`, `lorem`, `memory`, `memory_system`, `music`, `news`, `password_gen`, `pdf_reader`, `pomodoro`, `qrcode_gen`, `quotes`, `self_awareness`, `system`, `text_summarizer`, `text_tools`, `tip_calc`, `uuid_gen`, `vision`, `vision_mode`, `weather`, `wiki`, `youtube_controller`.

**49 handler modules `core/handlers/`:** `age`, `agents`, `alarm`, `automation`, `awareness`, `body_metrics`, `browser`, `clipboard_mgr`, `code_gen`, `code_search`, `color_info`, `context`, `converter`, `dev`, `dictionary`, `dispatcher`, `facts`, `files`, `hash_encoder`, `image_gen`, `images`, `ip_lookup`, `jokes`, `json_fmt`, `lorem`, `mail`, `media`, `memory_system`, `news`, `notification`, `password`, `pdf`, `pomodoro`, `qrcode`, `quotes`, `reminders`, `research`, `search`, `summarize`, `system`, `text_tools`, `tip`, `todo`, `tools`, `uuid`, `vision`, `vision_mode`, `weather`, `wiki`.

## Configuration

`utils/config.py` loads `.env` (without overriding variables already set in the environment):

| Var | Default | Purpose |
|---|---|---------|
| `GROQ_API_KEY` | `""` | Groq `qwen/qwen3.8-27b` (primary) |
| `GROQ_API_KEY_2` ... `_20` | `""` | More keys, used when the one before is busy or refused. The same works for every provider |
| `FLEXIE_AI_ORDER` | `groq,openai,deepseek,mistral,gemini,anthropic` | Provider order for `ACTIVE_PROVIDER=auto` |
| `FLEXIE_TASKS` | `on` | Task engine for jobs of several steps: `on`, `shadow`, `off` |
| `GROQ_FALLBACK_MODELS` | `openai/gpt-oss-120b,openai/gpt-oss-20b` | Tried in order when the main Groq model is rate-limited (limits are per model) |
| `GEMINI_API_KEY` / `GEMINI_MODEL` | `""` / `gemini-flash-latest` | Gemini (vision + chat fallback). A retired or hanging model falls back to `gemini-flash-lite-latest`, `gemini-flash-latest`, then `gemini-3.8-flash` |
| `OPENAI_API_KEY` etc. | `""` | OpenAI / DeepSeek / Mistral / Anthropic keys (each optional) |
| `FLEXIE_LLM_REQUEST_TIMEOUT` | `7` s | Per-request provider timeout (Gemini is raised to ≥ 15 s) |
| `FLEXIE_LOCAL_FIRST` | `0` | `0`: the local model answers only when every online model is at its limit, or without internet. `1`: it answers first |
| `FLEXIE_ENGINE` | `auto` | Preferred inference engine (`auto`, `ollama`, `brain`) |
| `FLEXIE_OLLAMA_KEEP_ALIVE` | `2m` | How long Ollama keeps a model in memory after a call (Ollama's own default is 5m). Shorter frees RAM/VRAM sooner; the next call reloads it |
| `FLEXIE_OLLAMA_THREADS` | half the cores (min 2) | CPU threads for local generation, so a local answer never pins every core. `0` lets Ollama decide |
| `FLEXIE_TRANSLATOR` | `off` | Local fine-tuned phrase-to-command model: `off`, `shadow` (log only; summary with `python -m evals.translator_shadow_report`), `on`, or `auto` (on when the model is installed in Ollama) |
| `FLEXIE_VOICE_BARGE_IN` | off | Keep the mic open while Flexie speaks so "stop" / "cancel" / "be quiet" interrupt it. Without echo cancellation only short stop phrases are accepted during speech; headphones work best |
| `FLEXIE_ECHO_CANCEL` | off | Take Flexie's own voice out of the microphone (needs `pywebrtc-audio`). Check it with `python -m tools.echo_test` |
| `FLEXIE_CODING_AGENT_ENABLED` | `1` | Master switch for delegating to Claude Code / Antigravity and for the build gate (see "External Coding Agents") |
| `FLEXIE_CODING_AGENT_AUTONOMY` | `workspace` | `full` (exact word) lets the agent skip its permission prompts. Operator-only: not settable from voice or the settings API |
| `FLEXIE_CODING_AGENT_TIMEOUT` / `_BUDGET_USD` / `_ROOT` / `_OPEN_RESULTS` | `900` s / `2.0` / `workspace/agent_projects` / `1` | Hard time limit per run, Claude Code spend cap, where projects are created, open results when done |
| `FLEXIE_RAG_VECTOR_BUDGET` | `1.0` s | Max time a turn waits for vector (Chroma + Ollama embedding) recall; after that the turn uses structured memory only. Minimum 0.05 |
| `OLLAMA_URL` | `http://localhost:11434` | Local engine (probe times out after 0.8 s) |
| `FLEXIE_VOICE` / `FLEXIE_TTS_MODE` | `en-GB-RyanNeural` / `neural` | Edge neural voice, or `sapi` for offline |
| `FLEXIE_MIC_DEVICE` | auto | Microphone device |
| `FLEXIE_HOTKEY` | `ctrl+alt+f` | Hotkey of the optional `Launcher` helper in `interface/launcher.py` (needs at least one modifier). `main.py` does not start it; the Qt HUD's own hotkey is a fixed Ctrl+Alt+F |
| `FLEXIE_PREWARM_BROWSER` | off | Start Flexie's Playwright Chromium at launch (3 s after start) for a faster first browser/YouTube command. Off by default because it opens a visible blank Chrome window |
| `FLEXIE_EMAIL` / `FLEXIE_PASS` | `""` | EmailEngine IMAP/SMTP (cached connection) |
| `FLEXIE_DATA_DIR` | project root | Where databases and runtime files live |
| `FLEXIE_CODE_OUTPUT_DIR` | `~/Downloads` | Where build-job project folders are created |
| `FLEXIE_JOB_MAX_FILES` / `FLEXIE_JOB_MAX_FILE_SIZE_KB` / `FLEXIE_JOB_TOKEN_BUDGET` | `60` / `300` / `150000` | Build-job limits |
| `FLEXIE_RETENTION_DAYS` | `30` | Telemetry and trace retention |
| `FLEXIE_CLIPBOARD_MONITOR` | off | Opt in to clipboard history |
| `FLEXIE_ALLOW_UNSIGNED_UI` | off | Accept unsigned UI datagrams (migration aid) |
| `FLEXIE_EXTRA_ORIGINS` / `FLEXIE_EXTENSION_IDS` | `""` | Extra browser origins / extension ids allowed by the REST API |
| `FLEXIE_MAIL_APPROVAL_WAIT` | `60` s | How long mail send/reply wait for approval |
| `FLEXIE_ALLOW_PLUGINS` | off | Load all top-level plugins (otherwise only names listed in a `plugins/allowed_plugins.txt` you create) |
| `FLEXIE_OPENAI_BRIDGE_ENABLED` / `_PORT` | | OpenAI-compatible bridge |
| `FLEXIE_PRICING_FILE` | built-in | Model price table for cost telemetry |
| `Config.KNOWLEDGE_ROOTS` | Documents/Desktop/Downloads | Folders the knowledge index scans |
| `MCP_CONFIG` | `.flexie_mcp.json` | External MCP server definitions (add `readOnlyTools` to let a server's tools run without confirmation) |

## REST & SSE API

`interface/api_server.py` — FastAPI service at `http://127.0.0.1:8768` (started by `main.py`; the port is checked first and a bind failure is logged as an error).

| Endpoint | Method | Description |
|---|---|---|
| `/health` | GET | Liveness probe (no auth) |
| `/command`, `/api/flexie/commands` | POST | Queue a command (`{"command": "..."}`, max length enforced; 429 when the queue is full) |
| `/api/flexie/status` | GET | Mode, awake state, active provider/model, job status |
| `/api/flexie/usage` | GET | Token / cost / latency totals and recent commands (from telemetry) |
| `/api/flexie/jobs` | GET | Build jobs |
| `/api/flexie/events` | GET | SSE: assistant state (`active`, `mode`) every 2 s; at most 8 concurrent streams |
| `/page-assist`, `/api/flexie/page-assistant` | POST | Ask about a page (url, title, content, selected text; size-limited) |
| `/api/flexie/approve`, `/api/flexie/reject` | POST | Resolve an approval by `request_id` |
| `/v1/chat/completions` | POST | OpenAI-compatible endpoint backed by Flexie's LLM chain |
| `/api/flexie/mail/*` | GET/POST | inbox, all, count, sent, folders, search, send, reply, compose-ai, summarize, delete, archive, mark-read, draft, move |

**Auth:** `Authorization: Bearer <token>` — the per-run token, also written to `.flexie_udp_token`. Host must be `localhost`/`127.0.0.1` on the right port; browser origins are limited to the extension (`FLEXIE_EXTENSION_IDS`) and `FLEXIE_EXTRA_ORIGINS`. **Mail send/reply block until you approve** them through `/approve` (wait set by `FLEXIE_MAIL_APPROVAL_WAIT`, default 60 s; 403 if nobody approves, nothing is sent).

```bash
# Send a command
curl -X POST http://127.0.0.1:8768/command \
  -H "Authorization: Bearer $(cat .flexie_udp_token)" \
  -H "Content-Type: application/json" \
  -d '{"command": "what is the weather in Chennai"}'

# Watch assistant state
curl -N http://127.0.0.1:8768/api/flexie/events \
  -H "Authorization: Bearer $(cat .flexie_udp_token)"
```

## Web Dashboard

Say **"open web ui"** (or press the dashboard button on the floating orb). It opens `http://localhost:8766` and talks
to Flexie over an authenticated local WebSocket; nothing is exposed to the network.

| Page | What it has |
|---|---|
| **Home** | Live CPU / memory / disk / network, system health, running services, storage, recent activity, quick actions and the command box. |
| **Features** | Every capability group and every command Flexie knows, read live from Flexie; search them and press **Try** to run one. |
| **About** | The author, the idea behind Flexie, what it is built with, and related projects. |
| **Settings -> AI providers** | Add or change API keys (write-only: the page only ever sees masked hints), pick each provider's model, choose **Automatic fallback** or **Always use one provider**. Changes apply instantly, no restart. |
| **Settings -> AI providers -> Ollama** | Server address (`http://localhost:11434/...`), **Test connection** (lists the models installed on that server; only this PC or your home network are allowed), switch to an installed model, and **Use Ollama for everything** for a fully local, free setup. |
| **Settings -> Behavior / Appearance / Memory / Connection** | Answer style and listening options, mode and orb style, the preferences Flexie learned (delete any), and the connection status. |

Fully local setup: install [Ollama](https://ollama.com), run `ollama pull qwen3:4b-instruct-2507-q4_K_M`, then in the
dashboard press **Test connection**, pick that model, press **Use Ollama for everything** and **Save and apply**.

## 3D Modelling and Molecules

Models are saved in `Documents\Flexie 3D` as `.obj` + `.mtl` (with colours), `.stl` (for 3D printing), a small
`.json` design (so they can be edited and undone) and an `.html` page: Flexie's own WebGL viewer, opened in your
browser. No 3D app, download or external library is needed.

| Say | What happens |
|---|---|
| "make a 3d model of a passenger jet" | Your AI model designs it from parts (box, sphere, cylinder, cone, frustum, torus, pyramid, rod, lathe, extrude); Flexie validates it, builds it, measures it and lets the AI correct it once. |
| "make a 3d model of a rocket" | The approved built-in rocket design (no AI call). Other built-in designs are an offline fallback. |
| "design a red 3d sphere of radius 3" | Built straight from your words. |
| "create a 3d molecule of caffeine" / "3d structure of aspirin" | The real 3D structure from PubChem, or RDKit from a SMILES; atoms labelled, bonds, formula, weight and element key. |
| "make the fins red", "change the colour white to black", "make it twice as big", "remove the engines" | Edits the model you just made or opened, in place, without an AI call. |
| "add a window near the top" | The AI edits the current design; Flexie checks it before saving. |
| "undo that" / "open the 3d rocket" / "list my 3d models" | Undo (5 steps), reopen by name, list. |

Viewer: drag to rotate, scroll to zoom, right-drag to pan; spin, solid / wireframe / x-ray, labels, light or dark
background, screenshot, fullscreen; the legend hides or shows parts (for molecules: whole elements).

The design prompt is written for small and local models too: a strict format, two worked examples, a "rod" shape
set by its two end points, and automatic repair of typical small-model JSON mistakes.

## MCP Integration

Flexie connects to any external MCP (Model Context Protocol) server via `core/mcp_adapter.py`:

```python
# .flexie_mcp.json — define external MCP servers
{
  "servers": [
    {
      "name": "filesystem",
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "/home/user"],
      "enabled": true
    },
    {
      "name": "github",
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-github"],
      "env": {"GITHUB_TOKEN": "ghp_..."}
    }
  ]
}
```

- **Auto-discovery** — calls `tools/list` RPC on startup; registers each tool into `ToolRegistry`.
- **Permission mapping** — read tools → `READ_ONLY`; write/exec tools → `SAFE_ACTION` or `USER_CONFIRMATION`.
- **Lifecycle management** — spawns server subprocess, heartbeats, reconnects on crash.
- **Protocol** — JSON-RPC 2.0 over stdio; HTTP transport also supported.

## External Coding Agents (Claude Code, Antigravity) and Web Chat Apps

Flexie can hand a coding task to an installed coding agent, let it work on its own, then tell you the result and open it (`core/coding_agents.py`, `core/handlers/coding_agent.py`):

```
ask claude code to build a habit tracker with streaks
use antigravity to build a landing page for my bakery
coding agent status          cancel the coding agent
open chatgpt                 open chatgpt and ask what is a monad
```

**Who does the work (the gate).** Flexie triages the request in microseconds (`classify_complexity`, no LLM call):

| You said | Flexie does |
|---|---|
| Named an agent ("ask Claude Code to…") | Runs it. No question about *who*. |
| Didn't name one, small code (a function, a script, a calculator) | Builds it itself with its own LLM, silently. |
| Didn't name one, a real project (an app, a site, a backend…) and an agent is installed | **Asks** which to use: the agent(s) installed, or "yourself". Say "no" to drop it. |
| Didn't name one, a real project, no agent installed | Builds it itself, exactly as before. |
| Anything vague ("build an app") | Asks what to build, once. |

The question expires after two minutes and never swallows an unrelated command (a different, confident command is routed normally).

**How an agent is run.** One task = one new folder under `workspace/agent_projects/`, and the agent starts inside it. No shell: an argv list through `core/jobs/process.run_tracked`, with a scrubbed environment (Flexie's own API keys are not passed on), output to temp files, a hard timeout and a process-tree kill on timeout or cancel.

| Autonomy | Claude Code flags | Meaning |
|---|---|---|
| `workspace` (default) | `--permission-mode acceptEdits` + an allow list (read/edit/write, python, node, npm, pytest, basic git) + a deny list (`rm`, `del`, `git push`, `curl`, `wget`, `powershell`, …) + `--max-budget-usd` | Edits files and runs ordinary dev commands inside its folder. Verified against the real CLI: a task that ran `rm` was denied and the file survived. |
| `full` | `--dangerously-skip-permissions` | Operator opt-in only: `FLEXIE_CODING_AGENT_AUTONOMY=full` in the environment. A voice command or a model reply can never enable it (and it is deliberately not in the settings allowlist). |

**Flexie monitors the agent while it works** (`run_streaming`, `StreamState`, `detect_needs`). It reads the agent's event stream live instead of waiting for the end:

| Flexie notices | What it does |
|---|---|
| What the agent is doing (writing `app.py`, running `pytest`, step count, files so far) | Streams it to the dashboard (`CODING_AGENT` events). Say "coding agent status" for a spoken update: *"Claude Code is running pytest, step 7, about 3 minutes in, 5 files so far."* Progress is shown, not spoken, so it does not talk over you. |
| It went quiet (`FLEXIE_CODING_AGENT_STALL_SECONDS`, default 120) | Says so once per silence and tells you how to cancel. The hard timeout and tree kill still apply. |
| It **asked you a question** (its reply ends with one) | Reads the question aloud and waits. Your answer is sent into the **same agent session** (`--resume` / `-s`), so it keeps its context. "That's all" wraps up with what it already built. |
| It was **blocked from an action** (a command outside its allow list) | Says what it wanted: *"Claude Code wants to run git init, but it isn't allowed to do that on its own. Say 'allow it' or 'skip'."* "Allow it" adds exactly that one command to its allow list and resumes. |
| It tried something that can never be approved by voice (`rm`, `del`, `git push`, `curl`, `wget`, `powershell`, `sudo`, anything with a wildcard or subshell) | Refuses, does not offer it, and reports it afterwards: *"it also tried to run rm a.txt, which I never allow."* |

A paused agent is not running (so it costs nothing while it waits). Flexie waits up to 10 minutes for your answer, then wraps the run up; a different command from you never gets swallowed as the answer, and the agent stays waiting. At most 5 question rounds per run. This whole loop was verified end to end against real Claude Code and OpenCode runs, not only fakes.

**Talking about the agent while it works** (`handle_contextual_query`, runs before routing). A real session showed why this is needed: "tell me the status" reached web search, "what prompt did you give open code?" reached the LLM (which invented a tool call), and "tell me the status" was filed as a *build request*, creating a junk "System Status Dashboard" job. With a recent agent run (any time while it works, and 30 minutes after; a bare "status?" only 5 minutes after) these are answered from the run itself:

| You say | Flexie answers |
|---|---|
| "tell me the status", "is that done?", "is the project ready?" | what it is doing now / the result, file count, and whether it was blocked |
| "what prompt did you give open code?" | the actual task and the instructions it was given |
| "fix that problem with open code", "complete the project", "continue" | sends the follow-up to the **same project folder**; the same agent resumes its own session (it remembers what it did), another agent is told what the project is. What went wrong last time travels with the request |
| "update the open code to add levels", "make the game faster", "add a pause button" **while it is still working** | queued: *"OpenCode is still working. I'll send that to OpenCode as soon as it finishes: …"*, then sent automatically (the "update the open code to" wrapper is stripped; a newer instruction replaces the queued one; cancelling drops it) |
| "once done let me know" | *"Okay, I'll tell you the moment OpenCode is done."* It used to become a 5-minute reminder |
| "run the game", "launch it", "show me the ui" (after it finished) | finds the entry point (the README's `python snake_game.py` first, then `main.py`/`app.py`, then the only script), then **asks** before running code an AI wrote. A web page (`index.html`) opens directly; an npm project is only explained, never run |
| anything unrelated (battery status, weather, "make that louder", "ask Claude Code to…") | not touched, goes to normal routing |

**Running what was built.** After you say yes, `python <file>` starts in the project folder with the **same scrubbed environment the agent had** (Flexie's API keys are not passed to agent-written code) and is watched for 3 seconds. It tells you if it is running, finished, or died instantly, and a missing package is named (*"the Python package pygame isn't installed. Install it with pip install pygame…"*). Flexie never installs packages for you. Verified against a real agent-built pygame game. The finish message puts "I opened…" and "Say 'run it' to try it" **before** a short summary, because Flexie cuts long speech and says "I've posted the full text to your screen" (the full summary still goes to the dashboard).

The same questions work while the agent is **paused waiting for you**: Flexie answers them and keeps waiting, and never forwards "what's the status?" to the agent as your answer. A status question can never become a build job (`core/jobs/handler.py`). Naming two agents ("opencode and antigravity") uses the available one and says which one could not be used. "Bye" stops any running agent before Flexie exits (it exits with `os._exit`, which skips `atexit`; a headless agent used to keep running and spending after Flexie quit).

What an agent prints is treated as untrusted data: control characters are stripped, it is truncated, and it is only spoken, never fed back into the command pipeline.

> **Command rules are guardrails, not a sandbox.** The deny list stops an agent running `rm` directly, but the agent may run Python or Node, which can do anything. A live test showed it: blocked from `rm junk.txt`, OpenCode deleted the file with Python's `os.remove` (in its own folder, as the task asked). What really contains it is that it starts in its own empty folder and a human reviews the result, not the command filter. For code you do not trust, run the agent inside Windows Sandbox or Docker.
>
> Things testing showed about these guardrails: (1) deny rules are anchored at the **start** of a command, because a leading wildcard also blocked harmless text like `echo "perform the task"` (a real false positive); OpenCode checks each sub-command of a compound line separately, so `echo hi; rm x` is still caught. The deny list and the "never approve by voice" list are generated from one word list so they cannot disagree, and that list includes PowerShell's `Remove-Item`, `Invoke-WebRequest`, `Start-Process` and friends. (2) An agent **can rewrite its own `opencode.json`** (it did, in a test). It had no effect during that run because OpenCode reads its config at startup, Flexie rewrites it before every launch, and it is made read-only, but that is a speed bump, not a lock. (3) `--max-budget-usd` is a **soft** limit checked between turns: a `$0.01` cap was overshot to about `$0.09` by one expensive turn. Treat the budget as an estimate.

**After it finishes** Flexie says what was built, then opens `index.html` in the browser (if there is one) and the folder in your IDE (Antigravity IDE, else VS Code, else Explorer; override with `FLEXIE_IDE_CMD`). Turn this off with `FLEXIE_CODING_AGENT_OPEN_RESULTS=0`.

**What is and isn't possible**

| Want | Status |
|---|---|
| Claude Code, unattended | Works. Verified end to end here (real `claude -p` run: files written, summary read back, deny list enforced). |
| Antigravity, unattended | Supported through its headless CLI, `agy -p` ([docs](https://antigravity.google/docs/cli/headless)). Not verified on this machine because `agy` is not installed here, and the docs/issue tracker report print-mode hangs on Windows ([issue 318](https://github.com/google-antigravity/antigravity-cli/issues/318), closed in September but re-reported on v1.4.10 in October). That is why every run has a hard timeout and a tree kill. `agy` needs one interactive sign-in first. |
| Sending a prompt into the Antigravity **IDE's** agent panel | **Not possible through any supported command.** The IDE's CLI (`antigravity-ide --help`, v1.107.0) only opens files, folders, diffs and extensions. Typing keystrokes into whichever window has focus could paste the prompt into the wrong app, so Flexie does not do that. If `agy` is missing it opens a fresh project in the IDE and puts the prompt on your clipboard; the final paste is yours. |
| ChatGPT / Claude / Gemini web apps | Flexie opens them in your browser. Only ChatGPT can be pre-filled (`chatgpt.com/?q=`, you press Enter; [sources](https://community.openai.com/t/url-query-param-to-open-chat-with-initial-message/64167)). Claude's web `?q=` was [reported broken](https://github.com/anthropics/claude-code/issues/8827) since October 2025; Claude Desktop has a [documented deep link](https://support.claude.com/en/articles/14729294-open-claude-desktop-with-a-link); Gemini has none, so the question is copied to the clipboard instead. A live back-and-forth with these sites would mean scripting their web UIs (fragile, login and bot checks); asking Claude/GPT/Gemini directly goes through Flexie's provider chain instead. |
| OpenCode (open source, free models) | Supported and verified here with its default free model, no account needed ([opencode.ai](https://opencode.ai)). Flexie runs `opencode run --format json` and resumes sessions with `-s`. **OpenCode on its defaults runs any shell command unattended** (it deleted a file with `rm` in a live test), so Flexie writes a permission policy into every project folder (`opencode.json`: edits allowed, a deny list, a dev-command allow list, everything else "ask", which headless runs auto-reject and Flexie turns into a question for you). Free models usually come with weaker privacy terms than paid ones: check before sending private code. Your npm-installed `opencode` here is broken (its postinstall step never ran, so `opencode --version` fails); Flexie finds the real binary next to it and says so if it cannot. Say "ask OpenCode to…" or "use open code to…". |
| Gemini CLI, Codex | Not supported yet (not installed here, so their flags could not be verified). Add an `AgentSpec` in `core/coding_agents.py`. |

Settings (all environment variables): `FLEXIE_CODING_AGENT_ENABLED` (default `1`), `FLEXIE_CODING_AGENT_AUTONOMY` (`workspace`), `FLEXIE_CODING_AGENT_TIMEOUT` (`900` s), `FLEXIE_CODING_AGENT_BUDGET_USD` (`2.0`, Claude Code), `FLEXIE_CODING_AGENT_ROOT`, `FLEXIE_CODING_AGENT_OPEN_RESULTS` (`1`), `FLEXIE_CODING_AGENT_STALL_SECONDS` (`120`), `FLEXIE_IDE_CMD`, `FLEXIE_OPENCODE_MODEL` (e.g. `opencode/big-pickle`; default is OpenCode's own free pick), `FLEXIE_CLAUDE_CLI` / `FLEXIE_ANTIGRAVITY_CLI` / `FLEXIE_OPENCODE_CLI` (explicit paths to the CLIs).

## Autonomous Dev Assistant

Flexie can build entire projects autonomously — just describe what you want:

```
build me a Flask todo REST API with SQLite
create a React dashboard that shows weather data
scaffold a Node.js CLI tool for file compression
```

**5-Phase Build Pipeline** (`core/jobs/`):

| Phase | What happens |
|---|---|
| **1. Plan** | LLM generates `PLAN.md` (stack, files, deps), `ACCEPTANCE.md` (criteria), `AGENTS.md` (role assignments) |
| **2. Scaffold** | Creates directory structure, writes stub files, commits phase to git |
| **3. Generate** | File-by-file LLM code generation with AST/JSON/HTML syntax validation; single-repair attempt on syntax fail |
| **4. Verify** | Stack detection (Python/Node/Rust/Java/Static), env setup (venv/npm), lint → tests → start → smoke-test |
| **5. Self-heal** | Up to 3 repair attempts; error-signature deduplication prevents infinite loops on same error |

**Git versioning** — every phase is committed; `undo last phase` rolls back via `git reset --hard HEAD~1`.

**Security** — path jail enforcement, secret neutralization (OPENAI/GROQ/GITHUB/AWS keys scrubbed), `.env.example` auto-generated.

**Resource caps** — max 60 files per project (`FLEXIE_JOB_MAX_FILES`), max 300 KB per file, token budget per job (`FLEXIE_JOB_TOKEN_BUDGET`, default 150,000; only calls that produce code count), hard caps on subprocesses.

**Where projects go** — each job gets its own folder `<slug>-<id>` under `Config.CODE_OUTPUT_DIR` (default `Downloads`, override with `FLEXIE_CODE_OUTPUT_DIR`), with its own git repo (git is never initialised inside a parent repo). A job that fails or is cancelled before producing any file removes its empty folder.

**Model failures** — if the model is rate-limited or down, the generator retries (pauses 3 s, then 8 s) and then fails that file with a clear message; the fallback text of the brain is never written into a file. Resume the job later to continue.

**Verification** — for static sites the verifier checks that `index.html` links to scripts/stylesheets that exist, are not stubs and are not error text; the test phase for stacks without tests says so instead of claiming success.

## Two modes: normal and interactive

| | Normal mode (default) | Interactive mode |
|---|---|---|
| Start / stop | always on | "start interactive mode" / "stop interactive mode" |
| Understands you with | keyword router + synonym second chance, the cloud agent for loose wording, the offline translator (shadow or on) | the same, plus everything about "the window in front" goes to the agent |
| Acts through | Flexie's commands (apps, files, media, mail, calendar, web, 3D...) | those commands **and** the controls of the window in front: it lists every button, field, tab and link with a number (Windows UI Automation) and presses, types, selects, scrolls; if an item is not in that list (a web page in your own Chrome, a canvas app) it finds it on a screenshot and moves the **real mouse pointer** there |
| Safety | danger gate, confirmations, injection checks | the same, plus: your own mouse or keyboard pauses it for 2 s, **Esc twice** stops it, a button that can send / delete / pay / sign in is confirmed first, password fields are never typed into, and after a mail or page tried to give orders every press is refused |
| Extra RAM | none | none (screenshots go to the vision model only for the pointer fallback) |

Inside interactive mode (each "start ... / stop ..."):

| Mode | What it does |
|---|---|
| **guide mode** | shows where to click (a green frame and the pointer) and tells you what to type; never acts |
| **private mode** | only the app in front is captured; every other window is blacked out before a screenshot leaves the PC, and window titles are hidden |
| **background mode** | uses the app's controls directly, never your mouse or keyboard, so you keep working |
| **dry run** | shows (blue frame) and says what it would do; clicks and types nothing |

An orange frame marks the control just before Flexie uses it. Each step the agent sees the control list **and** a
fresh screenshot (Freefall's design) and is told after every action whether the screen changed. Apps listed in
`FLEXIE_UI_EXCLUDE` (default: KeePass, 1Password, Bitwarden, LastPass, Dashlane) are never read, captured or used.
Per-app notes: "in outlook, always sign emails as Best, Dhanush" is followed in Outlook only ("my outlook notes",
"forget my outlook notes").

**Done checks** (`core/ui/proof.py`). Before Flexie says a screen task is done, it compares its own record of the run with
the controls on screen: a switch that is back where it was, text the app cleared, a wrong choice in a list, a page that
did not load, a file still marked as not saved, a dialog still waiting, a press that changed nothing. It looks once more,
and if the problem is still there it says "But I couldn't confirm it: ...". The checks read facts, not words, so they work
in any language.

**Faster steps** (`core/agent/live.py`). When the AI plans several steps, each one runs as soon as it is written. This needs
Groq, OpenAI, DeepSeek or Mistral as the first provider, and no screenshot. `FLEXIE_UI_STREAM=off` turns it off.

**Status bar and marks** (`core/ui/overlay.py`). The bar shows the current step and a Stop button. Bar and marks are left out
of screenshots and clicks pass through them. Guide mode can use a frame, circle, arrow or underline with a label and a
step number. `FLEXIE_UI_BAR=off` hides the bar.

**Screen pictures** (`core/ui/consent.py`). Flexie asks before the first one is sent. "stop sharing my screen" and "allow
sharing my screen" change it.

**An AI per kind of task** (dashboard > Settings > AI providers > "Open AI Provider & Feature Studio", `core/feature_ai.py`).
Each kind of task can get its own provider, key and model. Without "strict", the usual order takes over when that AI is at its
limit. When Flexie is set to use only Ollama, tasks given to an online AI stay on this PC. A saved key is only ever sent to
the saved address of its provider.

**When the local model stands in** (`core/ui/careful.py`). It only does so when every online model is at its limit, or there is
no internet. It then does one action at a time, asks before it uses a control you did not mention or presses one again,
and checks after each action whether anything is still missing. If an online model is free again within a few seconds,
Flexie waits for it instead.

**Practice test.** `python -m evals.ui_practice` runs 20 screen tasks with the real AI on test pages in a hidden browser. It
uses your API keys. `--local` tests the local model alone. With `--screen` it uses a real Chrome window and your mouse. Every page keeps its own record, so a task
passes only when it was really done.

Settings: `FLEXIE_UI_SCREEN=off` (no screenshots, control lists only), `FLEXIE_UI_PRIVATE=1` /
`FLEXIE_UI_BACKGROUND=1` (start in that mode), `FLEXIE_UI_EXCLUDE=...`, `FLEXIE_UI_OVERLAY=off`.

Examples in interactive mode: "click reload", "type laptops in the search box and press enter", "check the remember me
box", "open the second google account" (Gmail `/u/1/`), "click the blue Compose button", "scroll down a bit".

Instant commands (no AI call): copy, paste, cut, save, undo, redo, select all (not in a terminal); minimize / maximize /
restore the window, snap left / right, show desktop; click, double click, right click at the mouse pointer; scroll, "a
little more", "too far". Refresh, go back / forward, new / close / reopen tab and "find invoice" are instant only when a
browser is in front; "find invoice on this page" works in any app except classic Outlook. "Undo" is the app's undo,
"undo that" is Flexie's own.

Routines and saved skills work on screen too while the mode is on ("create a routine called standup: open slack, click
general"). A routine never asks: a step that can send, delete, close or pay is skipped, and it stops at the first step
that fails. A skill asks first. Scheduled routines never use the screen.

Calendar (both modes): "move my meeting with Ravi to 6 pm", "rename my 5 pm meeting to design review", "delete the
dentist appointment" are read back and happen only after **"confirm change"** ("keep it" drops the change).

Ideas and parts of the rules in `core/ui/` are adapted from [Freefall](https://github.com/walidboulanouar/freefall)
(MIT licence) and [OpenSkydive](https://github.com/wr-web/openskydive) (Apache-2.0).

## Jobs of several steps

```
search what photosynthesis is and who the nvidia ceo is, paste both in notepad, make an html report in downloads called test.html, close the notepad and open the report in edge
rename every photo in downloads to holiday 1, holiday 2
summarize notes.txt and save the summary as short.txt in downloads
```

- **Same file name:** same content is reused; "replace" keeps a backup of the old file; otherwise Flexie asks, and keeps both when nobody answers.
- **Notepad** is closed without asking only when this job opened that page and it still holds exactly what Flexie pasted.
- **Risky steps** (delete, send, shut down) still wait for your yes.
- `FLEXIE_TASKS=off` turns the engine off; `shadow` only logs its plans.

How far it gets (level 4: simple two-part jobs; level 6: jobs over many files), measured on a simulated desktop:

| Level | No AI | Local 4B model only |
|---|---|---|
| 4 | 3 of 18 | 13 of 18 |
| 6 | 1 of 12 | 7 of 12 |

Long jobs can still fail or be misunderstood. Closing the real Windows 11 Notepad has not been tried outside the simulated desktop.

## Limitations

- Windows 10/11 only (`pycaw`, `comtypes`, `os.startfile`) — Linux/Mac not supported yet.
- Needs mic permission; `pyaudio` optional but `SpeechRecognition` needs it.
- Groq free-tier rate limits — Flexie tries your other Groq keys, Groq's sibling models, then the next provider; if every provider fails it says so (it does not invent an answer).
- Only Gemini can look at images. If Gemini is overloaded or the key is missing, "describe my screen" falls back to reading the text on screen (needs Tesseract).
- Not exercised in a real browser or by eye: the dashboard's approval and API-keys dialogs, the Qt HUD's Ctrl+Alt+F hotkey and tray menu, what the Qt floating orb looks like, and camera hand tracking. What was run live: `python main.py` shows a 300x300 Qt tool window and opens no browser or bridge until asked, "open web ui" brings the dashboard up in about 2 s, "exit" leaves no process or port open, and no Chromium is started at launch. Also run: the dashboard page and all static files over HTTP, the WebSocket authenticating from the dashboard origin with a command round-trip, the settings message (masked hints), and jsdom checks of the modals. Hand gestures also need internet access to `cdn.jsdelivr.net` and `storage.googleapis.com`.
- Speech recognition uses Google ASR online; offline it needs faster-whisper (optional) or Vosk, and misheard commands are a known weak point.
- The first command after launch can wait a few seconds while the vector store and model clients finish starting in the background.
- Nothing in this repository has been tested against live voice input, a real model session, the browser extension, a real IMAP server, Docker or MCP servers in an automated way; those paths are covered by fakes only.
- Echo cancelling was tested with simulated echo, not yet with a real speaker and microphone.
- The local model stands in only when Ollama really uses the graphics card, and long jobs then take minutes.
- Vosk model `~/.cache/vosk/vosk-model-small-en-us-0.15` needed for offline STT.
- Playwright `browser_session/` persistent cookies stored on disk.
- VectorStore degrades to `[]` if `chromadb` not installed (`core/vector_store.py:44`).
- `flexie_activity.log` rotated (5MB×3) but can be verbose under heavy workloads.
- MCP servers must be installed separately (e.g. `npm i -g @modelcontextprotocol/server-filesystem`).
- Browser extension requires Developer Mode in Chrome/Edge — not published to web store.
- REST API (`api_server.py`) requires `fastapi` and `uvicorn`, which are listed under "REST API" in `requirements.txt`.
- Dev jobs workspace (`workspace/`) can grow large; no automatic cleanup.
- Captcha detection pauses browser automation — manual intervention required.

## Ports

All of them listen on this PC only.

| Port | Used for |
|---|---|
| 8765 | Dashboard WebSocket |
| 8766 | Dashboard page |
| 8768 | REST API |
| 9886, 9887 | Messages between Flexie and its own window (UDP) |

## Licences of parts

Flexie is MIT. The desktop window uses PyQt6 (GPL v3 or commercial). PDF reading uses `pypdf` (BSD-3-Clause); the earlier
AGPL `pymupdf` package is no longer used.
