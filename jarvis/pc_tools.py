"""Things Jarvis can do on your Windows PC."""
import datetime as dt
import os
import subprocess
import urllib.parse
import webbrowser
from pathlib import Path

import psutil

# Spoken name -> command. Anything not here is searched for in the Start Menu.
APPS = {
    "chrome": "chrome", "google chrome": "chrome", "edge": "msedge", "browser": "msedge",
    "notepad": "notepad", "calculator": "calc", "calc": "calc", "paint": "mspaint",
    "file explorer": "explorer", "explorer": "explorer", "files": "explorer",
    "task manager": "taskmgr", "cmd": "cmd", "command prompt": "cmd", "terminal": "wt",
    "powershell": "powershell", "vs code": "code", "vscode": "code", "visual studio code": "code",
    "settings": "ms-settings:", "word": "winword", "excel": "excel", "powerpoint": "powerpnt",
    "spotify": "spotify:", "whatsapp": "whatsapp:", "camera": "microsoft.windows.camera:",
    "store": "ms-windows-store:", "mail": "outlookmail:", "calendar": "outlookcal:",
}

START_MENU_DIRS = [
    Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
    Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
]


def open_app(name: str) -> str:
    key = name.lower().strip()
    if key in APPS:
        target = APPS[key]
        try:
            if target.endswith(":"):
                os.startfile(target)
            else:
                subprocess.Popen(f'start "" {target}', shell=True)
            return f"Opened {name}."
        except Exception as e:
            return f"Failed to open {name}: {e}"
    # search Start Menu shortcuts
    best = None
    for d in START_MENU_DIRS:
        if d.exists():
            for lnk in d.rglob("*.lnk"):
                stem = lnk.stem.lower()
                if key == stem:
                    best = lnk
                    break
                if key in stem and (best is None or len(stem) < len(best.stem)):
                    best = lnk
        if best is not None and best.stem.lower() == key:
            break
    if best:
        os.startfile(best)
        return f"Opened {best.stem}."
    return f"I couldn't find an app called '{name}' on this PC."


def close_app(name: str) -> str:
    key = name.lower().replace(" ", "")
    killed = []
    for p in psutil.process_iter(["name"]):
        pname = (p.info["name"] or "").lower()
        if key in pname.replace(" ", ""):
            try:
                p.terminate()
                killed.append(p.info["name"])
            except Exception:
                pass
    return f"Closed: {', '.join(sorted(set(killed)))}" if killed else f"No running app matches '{name}'."


def open_website(url: str) -> str:
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    webbrowser.open(url)
    return f"Opened {url}"


def search_in_browser(query: str, site: str = "google") -> str:
    q = urllib.parse.quote_plus(query)
    url = {"youtube": f"https://www.youtube.com/results?search_query={q}"}.get(
        site, f"https://www.google.com/search?q={q}")
    webbrowser.open(url)
    return f"Searching {site} for '{query}'."


def _endpoint_volume():
    from pycaw.pycaw import AudioUtilities
    speakers = AudioUtilities.GetSpeakers()
    if hasattr(speakers, "EndpointVolume"):  # newer pycaw
        return speakers.EndpointVolume
    from ctypes import POINTER, cast
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import IAudioEndpointVolume
    iface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return cast(iface, POINTER(IAudioEndpointVolume))


def set_volume(level: int | None = None, mute: bool | None = None) -> str:
    try:
        vol = _endpoint_volume()
        if mute is not None:
            vol.SetMute(1 if mute else 0, None)
        if level is not None:
            vol.SetMasterVolumeLevelScalar(max(0, min(100, int(level))) / 100, None)
        cur = round(vol.GetMasterVolumeLevelScalar() * 100)
        return f"Volume is {cur}%{' (muted)' if vol.GetMute() else ''}."
    except Exception as e:
        return f"Could not change volume: {e}"


def media_control(action: str) -> str:
    import keyboard
    keys = {"play_pause": "play/pause media", "next": "next track", "previous": "previous track"}
    if action not in keys:
        return "Unknown media action."
    keyboard.send(keys[action])
    return f"Media: {action}."


def take_screenshot() -> str:
    from PIL import ImageGrab
    folder = Path.home() / "Pictures" / "Jarvis"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"screenshot_{dt.datetime.now():%Y%m%d_%H%M%S}.png"
    ImageGrab.grab(all_screens=True).save(path)
    return f"Screenshot saved to {path}"


def system_status() -> str:
    parts = [f"CPU {psutil.cpu_percent(interval=0.5)}%",
             f"RAM {psutil.virtual_memory().percent}% used"]
    disk = psutil.disk_usage("C:\\")
    parts.append(f"C: drive {disk.free // 2**30} GB free of {disk.total // 2**30} GB")
    bat = psutil.sensors_battery()
    if bat:
        parts.append(f"battery {round(bat.percent)}%{' charging' if bat.power_plugged else ''}")
    return ", ".join(parts)


def lock_pc() -> str:
    import ctypes
    ctypes.windll.user32.LockWorkStation()
    return "PC locked."


def power(action: str, confirmed: bool) -> str:
    if not confirmed:
        return "NOT DONE: ask the user to confirm out loud first, then call again with confirmed=true."
    cmds = {"shutdown": "shutdown /s /t 15", "restart": "shutdown /r /t 15",
            "sleep": "rundll32.exe powrprof.dll,SetSuspendState 0,1,0", "cancel": "shutdown /a"}
    if action not in cmds:
        return "Unknown power action."
    subprocess.Popen(cmds[action], shell=True)
    return f"{action} started" + (" in 15 seconds (say 'cancel shutdown' to stop)." if action in ("shutdown", "restart") else ".")
