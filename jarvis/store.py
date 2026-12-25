"""Persistent data: things Jarvis remembers about you, today's checklist, one-off reminders."""
import datetime as dt
import json
import re
import threading
import uuid
from pathlib import Path

import os
# JARVIS_DATA_DIR lets tests use a throwaway folder so real data is never touched
DATA = Path(os.getenv("JARVIS_DATA_DIR") or Path(__file__).resolve().parent.parent / "data")
DATA.mkdir(parents=True, exist_ok=True)
(DATA / "days").mkdir(exist_ok=True)

DAY_NAMES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def _load(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _save(path: Path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


class Store:
    def __init__(self, profile: dict):
        self.profile = profile
        self.lock = threading.RLock()
        # For night owls: anything before this hour still counts as the previous day.
        self.rollover_hour = int(profile.get("day_rollover_hour", 4))

    def today(self) -> dt.date:
        """The 'logical' day — at 2 AM it is still yesterday until rollover_hour."""
        return (dt.datetime.now() - dt.timedelta(hours=self.rollover_hour)).date()

    # ---------- long-term memory ----------
    def facts(self) -> list[str]:
        return _load(DATA / "memory.json", [])

    def remember(self, fact: str) -> str:
        with self.lock:
            facts = self.facts()
            if fact not in facts:
                facts.append(fact)
                _save(DATA / "memory.json", facts)
        return f"Saved to memory: {fact}"

    def forget(self, text: str) -> str:
        with self.lock:
            facts = self.facts()
            keep = [f for f in facts if text.lower() not in f.lower()]
            _save(DATA / "memory.json", keep)
        return f"Removed {len(facts) - len(keep)} memory item(s)."

    # ---------- daily checklist (prayers + daily tasks) ----------
    def _day_path(self, day: dt.date) -> Path:
        return DATA / "days" / f"{day.isoformat()}.json"

    def checklist(self, day: dt.date | None = None, prayer_times: dict | None = None) -> list[dict]:
        """Today's items. Created on first use each day from profile + prayer times."""
        day = day or self.today()
        with self.lock:
            path = self._day_path(day)
            items = _load(path, None)
            if items is None:
                items = []
                for name, t in (prayer_times or {}).items():
                    items.append({"id": f"prayer:{name}", "label": f"{name} prayer", "time": t,
                                  "kind": "prayer", "done": False, "done_at": None})
                weekday = DAY_NAMES[day.weekday()]
                for i, task in enumerate(self.profile.get("daily_tasks") or []):
                    days = task.get("days", "daily")
                    if days != "daily" and weekday not in [d.lower()[:3] for d in days]:
                        continue
                    items.append({"id": f"task:{i}", "label": task["task"], "time": str(task.get("time", "")),
                                  "kind": "task", "follow_up": task.get("follow_up", True),
                                  "done": False, "done_at": None})
                if items:
                    _save(path, items)
            return items

    def mark_done(self, query: str, done: bool = True) -> str:
        with self.lock:
            items = self.checklist()
            q = re.sub(r"\d{1,2}:\d{2}", "", query.lower()).replace("namaz", "").replace("prayer", "").strip()
            # common alternate spellings of prayer names
            aliases = {"zuhr": "dhuhr", "zohar": "dhuhr", "zuhar": "dhuhr", "esha": "isha",
                       "magrib": "maghrib", "fajar": "fajr", "asar": "asr"}
            q = aliases.get(q, q)
            matches = [it for it in items if q and q in it["label"].lower()]
            if not matches:
                return f"No checklist item matches '{query}'. Items: " + ", ".join(i["label"] for i in items)
            for it in matches:
                it["done"] = done
                it["done_at"] = dt.datetime.now().strftime("%H:%M") if done else None
            _save(self._day_path(self.today()), items)
        return ("Marked done: " if done else "Marked NOT done: ") + ", ".join(m["label"] for m in matches)

    def mark_done_id(self, item_id: str):
        with self.lock:
            items = self.checklist()
            for it in items:
                if it["id"] == item_id:
                    it["done"], it["done_at"] = True, dt.datetime.now().strftime("%H:%M")
            _save(self._day_path(self.today()), items)

    def status_text(self) -> str:
        items = self.checklist()
        if not items:
            return "No checklist for today yet."
        lines = []
        def order(x):  # times after midnight (before rollover) sort at the end of the day
            t = x.get("time") or "99:99"
            return ("1" if t < f"{self.rollover_hour:02d}:00" else "0") + t
        for it in sorted(items, key=order):
            mark = f"DONE at {it['done_at']}" if it["done"] else "pending"
            lines.append(f"- {it.get('time') or '--:--'} {it['label']}: {mark}")
        return "\n".join(lines)

    def history_summary(self, days: int = 7) -> str:
        """How consistent you've been over the last N days (prayers + tasks)."""
        out = []
        for n in range(days, 0, -1):
            d = self.today() - dt.timedelta(days=n)
            items = _load(self._day_path(d), None)
            if not items:
                continue
            p = [i for i in items if i["kind"] == "prayer"]
            t = [i for i in items if i["kind"] == "task"]
            out.append(f"{d.isoformat()}: prayers {sum(i['done'] for i in p)}/{len(p)}, "
                       f"tasks {sum(i['done'] for i in t)}/{len(t)}")
        return "\n".join(out) or "No history yet."

    # ---------- one-off reminders ----------
    def reminders(self) -> list[dict]:
        return _load(DATA / "reminders.json", [])

    def add_reminder(self, text: str, when: dt.datetime) -> str:
        with self.lock:
            r = self.reminders()
            r.append({"id": uuid.uuid4().hex[:8], "text": text, "when": when.isoformat(timespec="minutes"),
                      "fired": False})
            _save(DATA / "reminders.json", r)
        return f"Reminder set for {when.strftime('%a %d %b %I:%M %p')}: {text}"

    def due_reminders(self) -> list[dict]:
        now = dt.datetime.now()
        with self.lock:
            r = self.reminders()
            due = [x for x in r if not x["fired"] and dt.datetime.fromisoformat(x["when"]) <= now]
            for x in due:
                x["fired"] = True
            if due:
                # keep only the last 200 to stop the file growing forever
                _save(DATA / "reminders.json", r[-200:])
        return due
