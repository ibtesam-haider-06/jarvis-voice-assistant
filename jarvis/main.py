"""J.A.R.V.I.S. — entry point.

    python run.py            voice + on-screen HUD
    python run.py --no-hud   voice only (console)
    python run.py --text     type instead of speaking (for testing)
    python run.py --mute     type, and don't speak replies
"""
import argparse
import os
import queue
import sys
import threading
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


def load_profile() -> dict:
    path = ROOT / "profile.yaml"
    if not path.exists():
        sys.exit("profile.yaml not found. Copy profile.example.yaml to profile.yaml and fill it in.")
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def notify(title: str, msg: str):
    try:
        from plyer import notification
        notification.notify(title=title, message=msg[:250], app_name="JARVIS", timeout=8)
    except Exception:
        pass


def greeting(name: str) -> str:
    import datetime as dt
    h = dt.datetime.now().hour
    part = ("Good morning" if 5 <= h < 12 else "Good afternoon" if 12 <= h < 17
            else "Good evening" if 17 <= h < 22 else "Working late again")
    return f"{part}, {name}. All systems are online." if part != "Working late again" else \
        f"Working late again, {name}? All systems online. I'm here when you need me."


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--text", action="store_true")
    ap.add_argument("--mute", action="store_true")
    ap.add_argument("--no-hud", action="store_true")
    args = ap.parse_args()
    if args.mute:
        args.text = True
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    load_dotenv(ROOT / ".env")
    if not (os.getenv("GEMINI_API_KEY") or os.getenv("GROQ_API_KEY")):
        print("⚠️  No AI key in .env. Get a FREE one at https://aistudio.google.com/apikey")

    from .brain import Brain
    from .scheduler import Scheduler
    from .store import Store

    profile = load_profile()
    store = Store(profile)
    brain = Brain(profile, store)
    events: queue.Queue = queue.Queue()
    Scheduler(profile, store, events).start()
    call_me = profile.get("call_me") or "sir"

    hud = None
    ui = lambda *a, **k: None  # noqa: E731
    if not args.text and not args.no_hud:
        try:
            from .hud import HUD
            holder = {}
            hud = HUD(on_click=lambda: holder["watcher"].press(), on_quit=lambda: os._exit(0))
            ui = lambda state=None, you=None, jarvis=None: hud.update(state, you, jarvis)  # noqa: E731
        except Exception as e:
            print(f"[hud] disabled: {e}")

    class _Silent:
        speaking = False
        def say(self, text): print(f"\n🤖 JARVIS: {text}\n")
        def beep(self): pass
        def stop(self): pass

    if args.mute:
        speaker = _Silent()
    else:
        from .voice import Speaker
        speaker = Speaker(os.getenv("TTS_VOICE", "en-GB-RyanNeural"), os.getenv("TTS_RATE", "+8%"), ui=ui)

    def think(prompt: str) -> str:
        ui("thinking")
        return brain.ask(prompt, on_tool=lambda name: ui("tool"))

    def handle_event(ev: dict):
        if ev["type"] == "brain":
            text = think(ev["prompt"])
            if ev.get("auto_done"):
                store.mark_done_id(ev["auto_done"])
        else:
            text = ev["text"]
        notify("JARVIS", text)
        speaker.say(text)
        return ev.get("context") if ev.get("listen_after") else None

    # ---------------- text mode ----------------
    if args.text:
        print("JARVIS text mode. Type 'exit' to quit.\n")
        threading.Thread(target=lambda: [handle_event(events.get()) for _ in iter(int, 1)], daemon=True).start()
        speaker.say(greeting(call_me))
        while True:
            try:
                line = input("🧑 YOU: ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if line.lower() in ("exit", "quit"):
                break
            if line:
                speaker.say(think(line))
        return

    # ---------------- voice mode ----------------
    from .voice import Listener, TriggerWatcher
    listener = Listener(ui=ui)
    watcher = TriggerWatcher(
        hotkey=os.getenv("HOTKEY", "ctrl+alt+j"),
        threshold=float(os.getenv("WAKE_THRESHOLD", "0.5")),
        announcements=events, speaker=speaker,
        use_wake_word=os.getenv("WAKE_WORD", "on").lower() != "off",
    )
    if hud:
        holder["watcher"] = watcher

    import re
    # Say one of these at the END of your command to tell Jarvis "I'm finished, do it".
    GO = (r"(?:you(?:'re| are)? good to go|good to go|go ahead|go for it|now go|okay,? go|ok,? go|"
          r"go jarvis|jarvis,? go|do it(?: now)?|execute|over and out|that'?s it|that'?s all|i'?m done)")
    GO_RE = re.compile(rf"(?:^|[\s,.!?]+)(?:jarvis[\s,]*)?(?:now[\s,]*)?{GO}[\s,.!]*(?:jarvis)?[\s.!]*$", re.I)
    CANCEL_RE = re.compile(r"\b(cancel(?: that)?|never ?mind|forget it|scratch that)[\s.!]*$", re.I)
    END_RE = re.compile(r"^(?:ok(?:ay)?[, ]*)?(stop listening|thanks?,? jarvis|thank you,? jarvis|goodbye|bye(?: jarvis)?)[.!]*$", re.I)
    go_mode = os.getenv("LISTEN_MODE", "go_phrase").lower() == "go_phrase"

    def collect_command(first: bool, needs_go: bool) -> str | None:
        """Listen until the command is complete.
        go-phrase mode: keep collecting everything you say, across pauses, until you say "go ahead"
        (or "that's it", "you're good to go"...). If you go quiet, Jarvis asks whether to go ahead."""
        parts: list[str] = []
        asked = False
        while True:
            heard = listener.listen(timeout=(8 if first else 6) if not parts else 12)
            if heard is None or heard == "":
                if not parts:
                    return None  # nothing said: conversation over
                if not needs_go or asked:
                    return " ".join(parts)  # stayed quiet after "shall I go ahead?" -> proceed
                ui("listening", jarvis="")
                speaker.say("Got it. Anything else, or shall I go ahead?")
                asked = True
                continue
            text = heard.strip()
            if not parts and END_RE.match(text):
                return "__END__"
            if CANCEL_RE.search(text):
                speaker.say("Cancelled.")
                return None
            if asked and re.match(r"^(yes|yeah|yep|sure|ok(?:ay)?|go|proceed|please)\b", text, re.I) and len(text) < 25:
                return " ".join(parts)
            done = GO_RE.search(text)
            if done:
                text = text[:done.start()].strip(" ,.")
            if text:
                parts.append(text)
            ui("listening", you=" ".join(parts))
            if done or not needs_go:
                return " ".join(parts) if parts else None
            asked = False  # he kept talking, so wait for the go signal again

    def voice_loop():
        speaker.say(greeting(call_me))
        if go_mode:
            print("[listen] Speak freely and pause as much as you like. Say \"go ahead\" when you're done.")
        while True:
            try:
                ui("idle")
                kind, item = watcher.wait()
                pending = None
                if kind == "announce":
                    pending = handle_event(item)
                    if not pending:
                        continue
                else:
                    speaker.beep()
                first, last_reply = True, ""
                while True:
                    # Answers to Jarvis's own questions ("yes", "no") don't need "go ahead".
                    needs_go = go_mode and not pending and not last_reply.rstrip().endswith("?")
                    command = collect_command(first, needs_go)
                    if not command:
                        break
                    if command == "__END__":
                        speaker.say("Very good.")
                        break
                    ui("thinking", you=command)
                    prompt = (pending + "\n" + command) if pending else command
                    pending, first = None, False
                    last_reply = think(prompt)
                    speaker.say(last_reply)
                    if watcher.trigger_event.is_set():  # interrupted with the hotkey -> listen again now
                        watcher.trigger_event.clear()
                        speaker.beep()
            except Exception as e:
                print(f"[main] error: {e}")

    if hud:
        threading.Thread(target=voice_loop, daemon=True).start()
        hud.run()
    else:
        try:
            voice_loop()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
