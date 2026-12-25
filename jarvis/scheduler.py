"""Background clock: prayer alerts, task reminders, follow-up checks, morning briefing, night review."""
import datetime as dt
import json
import queue
import threading
import time

from .prayer import get_prayer_times
from .store import DATA, DAY_NAMES, Store

PRAYER_NAME = {"Fajr": "Fajr", "Dhuhr": "Zuhr", "Asr": "Asr", "Maghrib": "Maghrib", "Isha": "Isha"}
FIRE_WINDOW = dt.timedelta(minutes=10)  # if the PC was asleep longer than this, skip the alert


def per_day(value, day: dt.date, default: str) -> str:
    """A time can be "08:30" or {mon: "07:15", default: "08:30"}."""
    if isinstance(value, dict):
        return str(value.get(DAY_NAMES[day.weekday()], value.get("default", default)))
    return str(value or default)


class Scheduler(threading.Thread):
    def __init__(self, profile: dict, store: Store, out: "queue.Queue"):
        super().__init__(daemon=True)
        self.profile, self.store, self.out = profile, store, out
        self.call_me = profile.get("call_me") or "Sir"

    def _at(self, day: dt.date, hhmm: str) -> dt.datetime | None:
        """Time on a logical day. '02:30' on Monday means Tuesday 02:30 (still Monday night)."""
        try:
            h, m = map(int, hhmm.split(":")[:2])
        except Exception:
            return None
        if h < self.store.rollover_hour:
            day = day + dt.timedelta(days=1)
        return dt.datetime.combine(day, dt.time(h, m))

    # Events are dicts put on the queue for the main loop:
    #   {"type": "say", "text": ..., "listen_after": bool, "context": str}
    #   {"type": "brain", "prompt": ...}   -> Jarvis composes the message himself
    def _events_for(self, day: dt.date) -> list[tuple[str, dt.datetime, dict]]:
        p = self.profile
        times = get_prayer_times(p, day)
        items = self.store.checklist(day, times)
        ev = []

        if (t := self._at(day, per_day(p.get("wake_time"), day, "08:00"))):
            ev.append(("briefing", t, {"type": "brain", "prompt":
                "SCHEDULED: Give me my morning briefing now. Greet me, tell me today's date, whether it's a "
                "university day, my prayer times, my tasks for today and one short line of motivation. "
                "Keep it under 8 sentences."}))
        if (t := self._at(day, per_day(p.get("sleep_time"), day, "23:00"))):
            weekly = " It's Friday, so also give my last 7 days prayer/task consistency (use get_history)." \
                if day.weekday() == 4 else ""
            ev.append(("night", t - dt.timedelta(minutes=30), {"type": "brain", "prompt":
                "SCHEDULED: Give me my end-of-day review. Tell me what I completed today, what I missed, "
                "praise what went well, gently push me on what I missed, and remind me of tomorrow's first "
                "thing." + weekly}))

        prayer_list = list(times.items())
        for idx, (name, hhmm) in enumerate(prayer_list):
            t = self._at(day, hhmm)
            if not t:
                continue
            ur = PRAYER_NAME.get(name, name)
            ev.append((f"prayer:{name}", t, {"type": "say",
                       "text": f"{self.call_me}, it's time for {ur} prayer."}))
            # follow-up: 40 min later, but never after the next prayer starts
            follow = t + dt.timedelta(minutes=40)
            if idx + 1 < len(prayer_list) and (nxt := self._at(day, prayer_list[idx + 1][1])):
                follow = min(follow, nxt - dt.timedelta(minutes=10))
            ev.append((f"prayer-check:{name}", follow, {"type": "say", "check_id": f"prayer:{name}",
                       "text": f"{self.call_me}, have you prayed {ur} yet?",
                       "listen_after": True,
                       "context": f"[Jarvis just asked whether I have prayed {name}. If I say yes, mark it done.]"}))

        tasks = p.get("daily_tasks") or []
        for it in items:
            if it["kind"] != "task" or not (t := self._at(day, it.get("time") or "")):
                continue
            idx = int(it["id"].split(":")[1])
            prompt = tasks[idx].get("jarvis_prompt") if idx < len(tasks) else None
            if prompt:  # Jarvis does this one himself (e.g. a tech news briefing)
                ev.append((it["id"], t, {"type": "brain", "prompt": f"SCHEDULED: {prompt}",
                                         "auto_done": it["id"]}))
                continue
            ev.append((it["id"], t, {"type": "say", "text": f"{self.call_me}, reminder: {it['label']}."}))
            if it.get("follow_up", True):
                ev.append((f"check:{it['id']}", t + dt.timedelta(minutes=60), {
                    "type": "say", "check_id": it["id"], "listen_after": True,
                    "text": f"{self.call_me}, did you get this done? {it['label']}.",
                    "context": f"[Jarvis just asked whether I finished: {it['label']}. If yes, mark it done.]"}))
        return ev

    def run(self):
        while True:
            try:
                self._tick()
            except Exception as e:
                print(f"[scheduler] {e}")
            time.sleep(20)

    def _tick(self):
        now = dt.datetime.now()
        day = self.store.today()
        fired_path = DATA / "days" / f"fired-{day.isoformat()}.json"
        try:
            fired = set(json.loads(fired_path.read_text()))
        except (FileNotFoundError, json.JSONDecodeError):
            fired = set()

        done_ids = {i["id"] for i in self.store.checklist(day) if i["done"]}
        changed = False
        for key, when, event in self._events_for(day):
            if key in fired or not (when <= now < when + FIRE_WINDOW):
                continue
            fired.add(key)
            changed = True
            if event.get("check_id") in done_ids:  # already done, no need to nag
                continue
            self.out.put(event)

        for r in self.store.due_reminders():
            self.out.put({"type": "say", "text": f"{self.call_me}, reminder: {r['text']}."})

        if changed:
            fired_path.write_text(json.dumps(sorted(fired)))
