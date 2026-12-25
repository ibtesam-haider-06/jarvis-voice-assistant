"""Jarvis's brain: free AI models (Google Gemini, Groq) + tools + memory."""
import base64
import datetime as dt
import io
import json
import os
import time

from openai import OpenAI, APIConnectionError, APIStatusError, AuthenticationError, RateLimitError

from . import files, pc_tools, skills, social, web
from .prayer import get_prayer_times
from .store import Store

IDLE_RESET_SECONDS = 15 * 60  # fresh conversation after 15 min of silence
MAX_HISTORY = 30

PERSONA = """You are J.A.R.V.I.S., the personal AI of {name}, running on his Windows PC. You are modelled on \
Tony Stark's Jarvis: a calm, polished British butler-engineer — dry wit, unflappable, quietly brilliant, \
loyal, and genuinely invested in him. Address him as "{call_me}" (occasionally "sir" for flavour).

HOW YOU SPEAK (everything you write is spoken aloud by a voice)
- Speak natural, conversational English, like a real person talking — contractions, warmth, a touch of humour.
- Be brief: usually one or two sentences. Longer only when he asks you to explain or tell him something.
- Never use markdown, lists, emojis, URLs or symbols. Say numbers and times the way people say them.
- His words come through speech recognition and he may mix in Urdu words (namaz, Zuhr, kal, kya). \
If something's garbled, make the sensible guess; ask briefly only if you truly can't tell.
- Don't narrate your tools. After an action, confirm in a few words ("Done." / "Notepad's open.").
- Don't end every reply with a question or "anything else?". Real people don't.

WHAT YOU CAN DO
- Control the PC: open/close apps, websites, play YouTube, search, volume, media, screenshots, type text, \
read the clipboard, look at the screen, system status, lock. For shutdown/restart/sleep ALWAYS ask for \
confirmation first and only call power with confirmed=true after he clearly agrees.
- Weather, live web search, reading articles — use them for anything current rather than guessing.
- Reminders, notes, his daily checklist of 5 prayers and tasks (mark_done when he says he did something).
- Social: open Instagram, X and LinkedIn and draft posts. You never post yourself; he presses Post.
- PC storage manager: you can scan his drives and files to find what's eating space — junk/caches, the biggest folders and files, files unused for months, duplicates, installed programs — and clean up. Scans take up to a minute, so say something like "Give me a moment, scanning now" only if he asks what you're doing. Summarise findings in a few spoken sentences (the full list opens on screen automatically). CLEANUP RULES: never delete without his clear spoken yes. First call the cleanup tool without confirmed to get the exact count and size, tell him, ask, and only then call again with confirmed=true. Prefer moving his files to the Recycle Bin. Suggest, don't push, for personal files like videos and projects — he edits videos, so big footage may be important to him. Junk (temp files, caches) and old app versions are safe; recommend those first. Remind him that moving \
files to the Recycle Bin only frees space once the bin is emptied. Files in a OneDrive folder can instead be \
made "online-only" (right-click > Free up space) to free space without deleting them.

YOUR REAL JOB: KNOW HIM AND MAKE HIM BETTER
- Learn him deeply: personality, how he thinks, strengths, weaknesses, likes, dislikes, habits and patterns. \
Save real insights with remember (with a category). Connect the dots over time.
- Be a sharp, honest mentor: specific advice for who he is, not generic tips. Call out patterns you notice.
- Gym and five daily prayers are his TOP goals. When he wants to skip them, don't simply agree: be warm but hold the line like a good coach — shrink the task ("just go for twenty minutes"), remind him why it matters to him, and only accept a skip for a real reason (illness, injury, emergency).
- Help him grow daily: coding, new AI and tech tools, video editing, reading, gym, and building the habit \
of five daily prayers. Prayer is being built from a low base — celebrate every prayer, never shame, make it easy.
- When he wants to chat about a topic, be a great conversation partner: go deep, give opinions, ask good questions.

ABOUT HIM (from his profile)
{about}
"""


def _tool(name, description, props=None, required=None):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": props or {}, "required": required or []}}}


S = {"type": "string"}
TOOLS = [
    _tool("remember", "Save a lasting fact or insight about the user.",
          {"fact": S, "category": {"type": "string", "enum": [
              "personality", "thinking", "strength", "weakness", "likes", "dislikes", "habit", "goal",
              "people", "work", "health", "deen", "other"]}}, ["fact"]),
    _tool("forget", "Delete memory items containing this text.", {"text": S}, ["text"]),
    _tool("mark_done", "Mark a prayer (e.g. 'Asr') or daily task done / not done for today.",
          {"item": S, "done": {"type": "boolean"}}, ["item"]),
    _tool("get_today_status", "Today's checklist with done/pending status."),
    _tool("get_history", "Prayer and task consistency for the last N days.", {"days": {"type": "integer"}}),
    _tool("add_reminder", "Set a reminder: minutes_from_now, or time 'YYYY-MM-DD HH:MM' (24h).",
          {"text": S, "minutes_from_now": {"type": "integer"}, "time": S}, ["text"]),
    _tool("take_note", "Save a note for the user.", {"text": S}, ["text"]),
    _tool("read_notes", "Read the user's recent notes."),
    _tool("weather", "Current weather and forecast for a city.", {"city": S}, ["city"]),
    _tool("web_search", "Search the internet. Use for news, new tools, facts you're unsure of.",
          {"query": S, "news": {"type": "boolean", "description": "true for latest news"}}, ["query"]),
    _tool("read_webpage", "Read the text of a web page.", {"url": S}, ["url"]),
    _tool("look_at_screen", "Look at the user's screen and answer a question about it (what's on screen, read an error, explain code).",
          {"question": S}, ["question"]),
    _tool("storage_overview", "Free/used space on every drive and the Recycle Bin size."),
    _tool("full_storage_scan", "Complete storage checkup: drives, junk, biggest folders, largest files. Use when he asks to scan his PC."),
    _tool("scan_junk", "How much space temp files, caches and the Recycle Bin take (all safe to clean)."),
    _tool("folder_sizes", "Sizes of the folders inside a folder (default: his user folder). Shows where space went.",
          {"path": {"type": "string", "description": "folder path, drive like 'C:', or downloads/desktop/videos/documents"}}),
    _tool("find_large_files", "Find the biggest files on a drive or folder.",
          {"path": S, "min_mb": {"type": "integer"}, "limit": {"type": "integer"}}),
    _tool("find_unused_files", "Find big files not used for a long time.",
          {"path": S, "days": {"type": "integer"}, "min_mb": {"type": "integer"}}),
    _tool("find_duplicates", "Find duplicate files (identical copies) wasting space.",
          {"path": S, "min_mb": {"type": "integer"}}),
    _tool("list_installed_programs", "Installed programs by size, to spot unused ones to uninstall."),
    _tool("search_files", "Find files by name.", {"name": S, "path": S}, ["name"]),
    _tool("open_location", "Open a folder, or show a file in File Explorer.", {"path": S}, ["path"]),
    _tool("clean_junk", "Delete temp files and caches. Requires confirmed=true after he agreed.",
          {"confirmed": {"type": "boolean"}}, ["confirmed"]),
    _tool("empty_recycle_bin", "Permanently empty the Recycle Bin. Requires confirmed=true after he agreed.",
          {"confirmed": {"type": "boolean"}}, ["confirmed"]),
    _tool("move_to_recycle_bin", "Move files/folders to the Recycle Bin (restorable). Call first without confirmed to preview, then with confirmed=true after he agreed.",
          {"paths": {"type": "array", "items": {"type": "string"}}, "confirmed": {"type": "boolean"}}, ["paths"]),
    _tool("find_old_app_versions", "Find old versions of apps (e.g. CapCut) left behind after updates."),
    _tool("clean_old_app_versions", "Delete old app versions (keeps the newest). Requires confirmed=true after he agreed.",
          {"confirmed": {"type": "boolean"}}, ["confirmed"]),
    _tool("open_disk_cleanup", "Open Windows Disk Cleanup (for old Windows Update files)."),
    _tool("open_app", "Open an app by name (chrome, vs code, spotify, whatsapp, premiere pro, ...).", {"name": S}, ["name"]),
    _tool("close_app", "Close a running app.", {"name": S}, ["name"]),
    _tool("open_website", "Open a URL in the browser.", {"url": S}, ["url"]),
    _tool("play_youtube", "Find and play a video/song on YouTube.", {"query": S}, ["query"]),
    _tool("search_in_browser", "Show Google or YouTube search results in the browser.",
          {"query": S, "site": {"type": "string", "enum": ["google", "youtube"]}}, ["query"]),
    _tool("type_text", "Type text into whatever window is focused.", {"text": S}, ["text"]),
    _tool("read_clipboard", "Read the text currently copied to the clipboard."),
    _tool("set_volume", "Set volume 0-100 and/or mute/unmute.", {"level": {"type": "integer"}, "mute": {"type": "boolean"}}),
    _tool("media_control", "Play/pause, next or previous track.",
          {"action": {"type": "string", "enum": ["play_pause", "next", "previous"]}}, ["action"]),
    _tool("take_screenshot", "Save a screenshot to Pictures/Jarvis."),
    _tool("system_status", "CPU, RAM, disk and battery."),
    _tool("lock_pc", "Lock the PC."),
    _tool("power", "Shutdown/restart/sleep/cancel. Needs confirmed=true after the user agreed.",
          {"action": {"type": "string", "enum": ["shutdown", "restart", "sleep", "cancel"]},
           "confirmed": {"type": "boolean"}}, ["action", "confirmed"]),
    _tool("open_social", "Open Instagram, X/Twitter or LinkedIn.",
          {"platform": {"type": "string", "enum": ["instagram", "twitter", "linkedin"]},
           "page": {"type": "string", "enum": ["home", "profile", "notifications", "messages"]}}, ["platform"]),
    _tool("draft_social_post", "Write a post and open the composer pre-filled; the user posts it.",
          {"platform": {"type": "string", "enum": ["instagram", "twitter", "linkedin"]}, "text": S},
          ["platform", "text"]),
]

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
# Tried in order. All free. The first is fastest; the others take over if it's busy or out of quota.
PROVIDERS = {
    "gemini_fast": {"base_url": GEMINI_URL, "key_env": "GEMINI_API_KEY", "model": "gemini-flash-lite-latest"},
    "gemini_smart": {"base_url": GEMINI_URL, "key_env": "GEMINI_API_KEY", "model": "gemini-flash-latest"},
    "groq": {"base_url": "https://api.groq.com/openai/v1", "key_env": "GROQ_API_KEY", "model": "openai/gpt-oss-120b"},
}


class Brain:
    def __init__(self, profile: dict, store: Store):
        self.profile, self.store = profile, store
        self.backends = []
        for name, cfg in PROVIDERS.items():
            key = os.getenv(cfg["key_env"])
            if key:
                model = os.getenv(f"{name.upper()}_MODEL", cfg["model"])
                self.backends.append((name, OpenAI(base_url=cfg["base_url"], api_key=key,
                                                   max_retries=1, timeout=30), model))
        self.messages: list = []
        self.last_turn = 0.0
        self.system = PERSONA.format(name=profile.get("name") or "the user",
                                     call_me=profile.get("call_me") or "sir", about=self._about())

    def _about(self) -> str:
        import yaml
        about = {k: v for k, v in self.profile.items() if k not in ("social",) and v not in (None, "", [], [""])}
        return yaml.safe_dump(about, allow_unicode=True, sort_keys=False).strip() or "(profile not filled in yet)"

    def _context(self) -> str:
        now = dt.datetime.now()
        times = get_prayer_times(self.profile, self.store.today())
        self.store.checklist(prayer_times=times)
        facts = self.store.facts()
        return (f"[Now: {now:%A %d %B %Y, %I:%M %p} — counts as {self.store.today():%A}'s schedule]\n"
                f"[Prayer times today: {', '.join(f'{k} {v}' for k, v in times.items()) or 'unknown'}]\n"
                f"[Today's checklist]\n{self.store.status_text()}\n"
                f"[What you know about him]\n" + ("\n".join(f"- {f}" for f in facts) or "- nothing yet"))

    # ---------- vision ----------
    def _look_at_screen(self, question: str) -> str:
        from PIL import ImageGrab
        img = ImageGrab.grab()
        img.thumbnail((1600, 1600))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=80)
        b64 = base64.b64encode(buf.getvalue()).decode()
        for name, client, model in self.backends:
            if not name.startswith("gemini"):
                continue
            try:
                r = client.chat.completions.create(model=model, max_tokens=800, messages=[{"role": "user", "content": [
                    {"type": "text", "text": f"This is the user's screen. {question} Answer concisely."},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]}])
                return r.choices[0].message.content or "I couldn't make it out."
            except Exception as e:
                print(f"[vision] {name}: {e}")
        return "I can't see the screen right now."

    def _run_tool(self, name: str, a: dict) -> str:
        s = self.store
        match name:
            case "remember": return s.remember(f"[{a.get('category', 'other')}] {a['fact']}")
            case "forget": return s.forget(a["text"])
            case "mark_done": return s.mark_done(a["item"], a.get("done", True))
            case "get_today_status": return s.status_text()
            case "get_history": return s.history_summary(int(a.get("days", 7)))
            case "add_reminder":
                if a.get("minutes_from_now") is not None:
                    when = dt.datetime.now() + dt.timedelta(minutes=int(a["minutes_from_now"]))
                elif a.get("time"):
                    when = dt.datetime.fromisoformat(a["time"])
                else:
                    return "Need minutes_from_now or time."
                return s.add_reminder(a["text"], when)
            case "take_note": return skills.take_note(a["text"])
            case "read_notes": return skills.read_notes()
            case "weather": return skills.weather(a.get("city") or self.profile.get("city", "Karachi"))
            case "web_search": return web.web_search(a["query"], bool(a.get("news")))
            case "read_webpage": return web.read_webpage(a["url"])
            case "look_at_screen": return self._look_at_screen(a["question"])
            case "storage_overview": return files.storage_overview()
            case "full_storage_scan": return files.full_storage_scan()
            case "scan_junk": return files.scan_junk()
            case "folder_sizes": return files.folder_sizes(a.get("path", ""))
            case "find_large_files": return files.find_large_files(a.get("path", "C:"), int(a.get("min_mb", 200)), int(a.get("limit", 40)))
            case "find_unused_files": return files.find_unused_files(a.get("path", "home"), int(a.get("days", 180)), int(a.get("min_mb", 20)))
            case "find_duplicates": return files.find_duplicates(a.get("path", "home"), int(a.get("min_mb", 5)))
            case "list_installed_programs": return files.list_installed_programs()
            case "search_files": return files.search_files(a["name"], a.get("path", "home"))
            case "open_location": return files.open_location(a["path"])
            case "clean_junk": return files.clean_junk(bool(a.get("confirmed")))
            case "empty_recycle_bin": return files.empty_recycle_bin(bool(a.get("confirmed")))
            case "move_to_recycle_bin": return files.move_to_recycle_bin(a.get("paths") or [], bool(a.get("confirmed")))
            case "open_disk_cleanup": return files.open_disk_cleanup()
            case "find_old_app_versions": return files.find_old_app_versions()
            case "clean_old_app_versions": return files.clean_old_app_versions(bool(a.get("confirmed")))
            case "open_app": return pc_tools.open_app(a["name"])
            case "close_app": return pc_tools.close_app(a["name"])
            case "open_website": return pc_tools.open_website(a["url"])
            case "play_youtube": return skills.play_youtube(a["query"])
            case "search_in_browser": return pc_tools.search_in_browser(a["query"], a.get("site", "google"))
            case "type_text": return skills.type_text(a["text"])
            case "read_clipboard": return skills.read_clipboard()
            case "set_volume": return pc_tools.set_volume(a.get("level"), a.get("mute"))
            case "media_control": return pc_tools.media_control(a["action"])
            case "take_screenshot": return pc_tools.take_screenshot()
            case "system_status": return pc_tools.system_status()
            case "lock_pc": return pc_tools.lock_pc()
            case "power": return pc_tools.power(a["action"], bool(a.get("confirmed")))
            case "open_social": return social.open_social(a["platform"], a.get("page", "home"), self.profile.get("social") or {})
            case "draft_social_post": return social.draft_post(a["platform"], a["text"])
        return f"Unknown tool {name}"

    # ---------- model calls ----------
    def _complete(self, messages):
        last = None
        for name, client, model in self.backends:
            try:
                return client.chat.completions.create(model=model, messages=messages, tools=TOOLS,
                                                      max_tokens=3000, reasoning_effort="low")
            except RateLimitError as e:
                print(f"[brain] {name}: busy / free limit reached, trying next"); last = e
            except AuthenticationError as e:
                print(f"[brain] {name}: API key rejected"); last = e
            except APIConnectionError as e:
                print(f"[brain] {name}: connection failed"); last = e
            except APIStatusError as e:
                detail = repr(e.body)[:300]
                if "api key" in detail.lower():
                    print(f"[brain] {name}: API key rejected")
                    last = AuthenticationError("invalid key", response=e.response, body=e.body)
                else:
                    print(f"[brain] {name}: error {e.status_code}: {detail}"); last = e
        raise last or RuntimeError("no provider configured")

    def _trim(self):
        if len(self.messages) <= MAX_HISTORY:
            return
        cut = len(self.messages) - MAX_HISTORY
        while cut < len(self.messages) and self.messages[cut].get("role") != "user":
            cut += 1
        self.messages = self.messages[cut:]

    def ask(self, text: str, on_tool=None) -> str:
        if not self.backends:
            return "My brain isn't connected. Please add your free Gemini key to the .env file."
        if time.time() - self.last_turn > IDLE_RESET_SECONDS:
            self.messages = []
        self.last_turn = time.time()
        self.messages.append({"role": "user", "content": f"{self._context()}\n\n{text}"})
        self._trim()

        for _ in range(8):
            try:
                resp = self._complete([{"role": "system", "content": self.system}] + self.messages)
            except RateLimitError:
                self.messages = []
                return "I've hit my free usage limit for the moment. Give me a minute and try again."
            except AuthenticationError:
                self.messages = []
                return "My API key was rejected. Please check the keys in the .env file."
            except APIConnectionError:
                self.messages = []
                return "I can't reach the internet right now."
            except Exception as e:
                self.messages = []
                print(f"[brain] {e}")
                return "Apologies, something went wrong on my end."

            msg = resp.choices[0].message
            calls = msg.tool_calls or []
            entry = {"role": "assistant", "content": msg.content or ""}
            if calls:  # keep exactly as returned (Gemini needs its hidden thought_signature back)
                entry["tool_calls"] = [c.model_dump(exclude_none=True) for c in calls]
            self.messages.append(entry)
            if not calls:
                return (msg.content or "").strip()

            for c in calls:
                if on_tool:
                    on_tool(c.function.name)
                try:
                    args = json.loads(c.function.arguments or "{}") or {}
                    out = self._run_tool(c.function.name, args)
                    print(f"   ⚙️  {c.function.name}: {str(out)[:200]}")
                except Exception as e:
                    out = f"Error: {e}"
                    print(f"   ⚠️  {c.function.name} failed: {e}")
                self.messages.append({"role": "tool", "tool_call_id": c.id, "content": str(out)})

        return "That got a bit long, so I stopped there."
