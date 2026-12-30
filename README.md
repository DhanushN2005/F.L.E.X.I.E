# Flexie 2.0

A voice and text AI assistant for Windows. Tell it what you want in plain words: it opens apps, works with files, searches the web, writes reports, manages reminders and mail, and can click and type in the window in front of you.

Everyday commands work without any AI model. Chat, writing and jobs of several steps need one: a free Groq or Gemini key, or a local Ollama model.

## Install

You need Windows 10 or 11, Google Chrome, and Python 3.12 (3.10 or newer works).

```bat
git clone https://github.com/DhanushN2005/F.L.E.X.I.E.git
cd F.L.E.X.I.E
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m playwright install chromium
copy .env.example .env
```

Add at least one key to `.env`:

- `GROQ_API_KEY` from [console.groq.com](https://console.groq.com)
- `GEMINI_API_KEY` from [aistudio.google.com](https://aistudio.google.com) (also lets Flexie look at your screen)

For free local AI instead, install [Ollama](https://ollama.com) and run `ollama pull qwen3:4b-instruct-2507-q4_K_M`.

## Run

```bat
python -m core.doctor
python main.py
```

The first command checks for anything missing. The second starts Flexie with its floating orb. Press **Ctrl+Alt+F** to type a command, or say "open web ui" for the dashboard.

## What you can say

| For | Example |
|---|---|
| Apps and web | "open notepad", "search for cats", "play a song on youtube" |
| Files | "create folder test", "rename every photo in downloads to holiday 1, holiday 2" |
| Reminders | "remind me to buy milk at 6 pm", "set a timer for 5 minutes" |
| Mail and calendar | "check gmail", "move my meeting with Ravi to 6 pm" |
| Jobs of several steps | "search what photosynthesis is, make an html report in downloads called test.html and open it in edge" |
| 3D | "make a 3d model of a desk lamp", "create a 3d molecule of caffeine" |
| Coding | "ask claude code to build a habit tracker" |
| Help | "what can you do?" |

## Interactive mode

Say **"start interactive mode"** and Flexie works in the window in front of you: "click reload", "type laptops in the search box and press enter".

- **Stop or pause:** a bar at the top shows the current step with a **Stop** button; Esc twice also stops. Using your own mouse or keyboard pauses it.
- **Checks before "done":** it compares the screen with what it did, and tells you when it couldn't confirm the result.
- **Guide mode** shows where to click with arrows, circles and labels, but never clicks. **Dry run** says what it would do.
- **Private mode** captures only the app in front. **Background mode** leaves your mouse and keyboard free.

It works from the window's list of controls. If it needs to see the screen, it asks before the first picture goes to Gemini. Say "stop sharing my screen" to take that back.

## Several API keys

If a key is busy or refused, Flexie tries your next key, then the next provider, then the local model.

```bat
python -m core.key_router add groq
python -m core.key_router list
```

Keys from the same account share one limit, so a second one adds no extra requests.

## Safety

- Deleting, sending, paying and shutting down wait for your "confirm". Read the list before you confirm.
- Interactive mode never types into password fields, and private files such as `.env` are protected.
- Your data stays on your PC, except what is sent to the AI, speech and web services you use.

## Limits

- Long or unusual jobs can still fail or be misunderstood.
- Speech recognition and the default voice use online services. [Offline voice](docs/OFFLINE_VOICE.md) is optional.
- Interactive mode has automated tests, but no measured success rate on real apps yet.

## Tests

```bat
pip install pytest pytest-timeout ruff
python -m pytest tests
python -m ruff check .
python -m evals.run
python -m evals.agent_run
```

About 5,100 tests. GitHub runs these checks on every push to `main`.

## More

- [Reference](docs/REFERENCE.md): all settings, commands, REST API, dashboard, MCP
- [Architecture](docs/ARCHITECTURE.md): how it works inside
- [All documentation](docs/README.md)

## Credits and licence

Made by **Dhanush N**: [Portfolio](https://dhanushnataraj.netlify.app) · [GitHub](https://github.com/DhanushN2005) · [LinkedIn](https://www.linkedin.com/in/dhanushnataraj/)

Interactive mode uses ideas and some rules from [Freefall](https://github.com/walidboulanouar/freefall) (MIT) and [OpenSkydive](https://github.com/wr-web/openskydive) (Apache-2.0).

[MIT licence](LICENSE). The desktop window uses PyQt6, which has its own licence (GPL v3 or commercial); check that before you distribute Flexie.
