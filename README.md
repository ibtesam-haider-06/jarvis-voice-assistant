# Jarvis Voice Assistant

| Name | Enrollment |
|---|---|
| Ibtesam Haider Cheema | 02-136232-020 |

BS Artificial Intelligence, Bahria University Karachi Campus · **[Project report (PDF)](<Jarvis Voice Assistant - Ibtesam Haider Cheema - 02-136232-020.pdf>)**

British-voiced, English-speaking assistant with an Iron Man style on-screen reactor.

## Setup
1. Free keys: Gemini at https://aistudio.google.com/apikey and Groq at https://console.groq.com/keys
2. Copy `.env.example` to `.env` and paste the keys after `GEMINI_API_KEY=` and `GROQ_API_KEY=` (no spaces).
3. Copy `profile.example.yaml` to `profile.yaml` and fill in your details.
4. Double-click `start_jarvis.bat` (Windows, Python 3.13). The first run installs everything it needs.

## Talking to Jarvis
- Say **"Hey Jarvis"**, press **Ctrl+Alt+J**, or **click the reactor**.
- Keep talking naturally — he keeps listening for follow-ups until you go quiet.
- Interrupt him any time: **Ctrl+Alt+J** or click (interrupt + talk), **Esc** (just stop).
- Say "that's all" / "thanks Jarvis" to end a conversation.
- Reactor colours: dim cyan = waiting, bright cyan = listening, amber = thinking, purple = working, blue = speaking.
- Drag the reactor to move it; right-click for Hide / Quit.

## What he can do
Prayers and daily routine with check-ins, morning briefing, night review, reminders, notes, memory of your
personality and habits, life coaching, weather, live web search and news, reading articles, looking at your
screen ("what's this error?"), opening/closing apps and sites, playing YouTube, typing for you, reading your
clipboard, volume and media, screenshots, system status, lock/shutdown (asks first), Instagram/X/LinkedIn
(opens them and drafts posts — you press Post).

## PC storage manager
Ask things like "scan my PC", "what's wasting my storage?", "find big files I haven't used",
"find duplicates in Downloads", "clean the junk", "remove old CapCut versions".
Jarvis always tells you the size and asks before deleting anything. Your own files go to the Recycle
Bin (restorable); only caches, temp files and old app versions are deleted outright. System and program
folders are blocked in code. Full scan lists open as text files in `data/reports/`.

## Modes
- `start_jarvis.bat --text` — type instead of talk
- `start_jarvis.bat --no-hud` — no on-screen reactor

## Files
- `profile.yaml` — who you are and your routine
- `data/` — memory, notes, daily checklists, reminders

`.env`, `profile.yaml` and `data/` hold your keys and personal details, so Git ignores them.

## How the code is organised

| File | What it does |
|---|---|
| `jarvis/main.py` | Starts everything and runs the conversation loop |
| `jarvis/brain.py` | Talks to the language models and calls the tools |
| `jarvis/voice.py` | Wake word, speech recognition and speech |
| `jarvis/hud.py` | The on-screen reactor |
| `jarvis/scheduler.py`, `jarvis/prayer.py` | Reminders, check-ins and prayer times |
| `jarvis/files.py` | Storage scan and cleanup |
| `jarvis/pc_tools.py`, `jarvis/skills.py`, `jarvis/web.py`, `jarvis/social.py` | PC control, weather and other skills, web search, post drafts |
| `jarvis/store.py` | Saves memory, notes and daily logs |

## Author

[Ibtesam Haider Cheema](https://github.com/ibtesam-haider-06)
