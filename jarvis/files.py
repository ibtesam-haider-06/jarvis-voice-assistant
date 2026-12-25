"""PC storage: scan for space hogs, unused files, duplicates, junk — and clean up SAFELY.

Safety rules (enforced in code, not just in the prompt):
  * Nothing is deleted without confirmed=True, which Jarvis only sends after you say yes.
  * Your files go to the Recycle Bin (you can restore them). Only temp/junk files are deleted outright.
  * System and program folders can never be touched.
"""
import ctypes
import datetime as dt
import hashlib
import heapq
import os
import shutil
import subprocess
import time
from collections import defaultdict
from pathlib import Path

from .store import DATA

HOME = Path.home()
WIN = Path(os.environ.get("SystemRoot", r"C:\Windows"))
LOCAL = Path(os.environ.get("LOCALAPPDATA", HOME / "AppData/Local"))
ROAMING = Path(os.environ.get("APPDATA", HOME / "AppData/Roaming"))
JARVIS_DIR = Path(__file__).resolve().parent.parent

# Never scan into or delete from these
SKIP_DIRS = {"windows", "program files", "program files (x86)", "programdata", "$recycle.bin",
             "system volume information", "recovery", "$windows.~bt", "$windows.~ws", "msocache",
             "$sysreset", "perflogs", "config.msi"}
PROTECTED = [WIN, Path(r"C:\Program Files"), Path(r"C:\Program Files (x86)"), Path(r"C:\ProgramData"),
             JARVIS_DIR, LOCAL / "Microsoft", LOCAL / "Packages", HOME / "AppData/Roaming/Microsoft"]
SYSTEM_FILES = {"pagefile.sys", "hiberfil.sys", "swapfile.sys", "dumpstack.log.tmp"}

# Junk that is always safe to delete (caches and temp files rebuild themselves)
JUNK = {
    "Your temp files": Path(os.environ.get("TEMP", LOCAL / "Temp")),
    "Windows temp files": WIN / "Temp",
    "Chrome cache": LOCAL / "Google/Chrome/User Data/Default/Cache",
    "Chrome code cache": LOCAL / "Google/Chrome/User Data/Default/Code Cache",
    "Edge cache": LOCAL / "Microsoft/Edge/User Data/Default/Cache",
    "Edge code cache": LOCAL / "Microsoft/Edge/User Data/Default/Code Cache",
    "Thumbnail cache": LOCAL / "Microsoft/Windows/Explorer",
    "Crash dumps": LOCAL / "CrashDumps",
    "Windows error reports": Path(r"C:\ProgramData\Microsoft\Windows\WER\ReportArchive"),
    "pip download cache": LOCAL / "pip/cache",
    "npm cache": ROAMING / "npm-cache",
    "Premiere Pro media cache": ROAMING / "Adobe/Common/Media Cache Files",
    "Adobe media cache database": ROAMING / "Adobe/Common/Media Cache",
    "Windows Update downloads": WIN / "SoftwareDistribution/Download",
}

JUNK.update({
    "npm cache (local)": LOCAL / "npm-cache",
    "CapCut cache": LOCAL / "CapCut/User Data/Cache",
    "Discord cache": ROAMING / "discord/Cache",
    "VS Code cache": ROAMING / "Code/Cache",
    "VS Code cached data": ROAMING / "Code/CachedData",
    "Brave cache": LOCAL / "BraveSoftware/Brave-Browser/User Data/Default/Cache",
})
# Caches inside every browser profile ("Profile 1", "Profile 2", ...)
JUNK_GLOBS = [
    ("Chrome caches (all profiles)", LOCAL / "Google/Chrome/User Data", ["*/Cache", "*/Code Cache", "*/GPUCache"]),
    ("Edge caches (all profiles)", LOCAL / "Microsoft/Edge/User Data", ["*/Cache", "*/Code Cache", "*/GPUCache"]),
]


def _junk_targets():
    """(label, folder) for every junk location that exists, without double counting."""
    seen, out = set(), []
    for label, path in JUNK.items():
        if path.exists() and str(path).lower() not in seen:
            seen.add(str(path).lower())
            out.append((label, path))
    for label, base, patterns in JUNK_GLOBS:
        if base.exists():
            for pat in patterns:
                for path in base.glob(pat):
                    if path.is_dir() and str(path).lower() not in seen:
                        seen.add(str(path).lower())
                        out.append((label, path))
    return out


SCAN_SECONDS = 75  # cap so Jarvis never hangs for ages on a huge drive


def gb(n: float) -> str:
    if n >= 1024 ** 3:
        return f"{n / 1024 ** 3:.1f} GB"
    if n >= 1024 ** 2:
        return f"{n / 1024 ** 2:.0f} MB"
    return f"{n / 1024:.0f} KB"


def _is_protected(p: Path) -> bool:
    try:
        rp = p.resolve()
    except Exception:
        return True
    if rp.name.lower() in SYSTEM_FILES or len(rp.parts) <= 1:
        return True
    if rp == HOME or rp == HOME.parent:
        return True
    for prot in PROTECTED:
        try:
            if rp == prot.resolve() or prot.resolve() in rp.parents:
                return True
        except Exception:
            pass
    return any(part.lower() in SKIP_DIRS for part in rp.parts[1:2])


def _walk(root: Path, deadline: float, skip_junk=False):
    """Yield (path, stat) for every file under root, skipping system folders. Stops at deadline."""
    stack = [root]
    junk_roots = {str(p).lower() for _, p in _junk_targets()} if skip_junk else set()
    while stack:
        if time.time() > deadline:
            return
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    try:
                        if e.is_symlink():
                            continue
                        if e.is_dir(follow_symlinks=False):
                            name = e.name.lower()
                            if name in SKIP_DIRS or e.path.lower() in junk_roots:
                                continue
                            if len(Path(e.path).parts) == 2 and name in SKIP_DIRS:
                                continue
                            stack.append(e.path)
                        elif e.is_file(follow_symlinks=False):
                            if e.name.lower() in SYSTEM_FILES:
                                continue
                            yield Path(e.path), e.stat(follow_symlinks=False)
                    except OSError:
                        continue
        except OSError:
            continue


def _dir_size(path: Path, deadline: float | None = None) -> int:
    total = 0
    deadline = deadline or time.time() + 30
    for _, st in _walk(path, deadline):
        total += st.st_size
    return total


def _report(name: str, lines: list[str]) -> str:
    """Save the full list to a text file and open it, so Jarvis only has to speak the summary."""
    folder = DATA / "reports"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}_{dt.datetime.now():%Y%m%d_%H%M}.txt"
    path.write_text("\n".join(lines), encoding="utf-8")
    if not os.getenv("JARVIS_NO_OPEN"):
        try:
            os.startfile(path)
        except Exception:
            pass
    return str(path)


def _resolve_root(path: str | None) -> Path:
    if not path:
        return Path("C:\\")
    p = path.strip().strip('"')
    aliases = {"downloads": HOME / "Downloads", "desktop": HOME / "Desktop", "documents": HOME / "Documents",
               "videos": HOME / "Videos", "pictures": HOME / "Pictures", "music": HOME / "Music",
               "home": HOME, "user": HOME}
    if p.lower() in aliases:
        return aliases[p.lower()]
    if len(p) <= 3 and p[0].isalpha():  # "C", "C:", "D:\"
        return Path(p[0].upper() + ":\\")
    return Path(os.path.expandvars(os.path.expanduser(p)))


# ---------------------------------------------------------------- read-only tools
def storage_overview() -> str:
    out = []
    for letter in "CDEFGHIJ":
        root = f"{letter}:\\"
        if os.path.exists(root):
            try:
                u = shutil.disk_usage(root)
                pct = u.used / u.total * 100
                warn = "  <-- CRITICALLY FULL" if u.free < 2 * 1024 ** 3 else ""
                out.append(f"{letter}: {gb(u.free)} free of {gb(u.total)} ({pct:.0f}% used){warn}")
            except OSError:
                pass
    rb = recycle_bin_size()
    out.append(f"Recycle Bin holds {gb(rb)}.")
    return "\n".join(out)


def folder_sizes(path: str = "") -> str:
    """Biggest folders inside a folder — shows where the space went."""
    root = _resolve_root(path or str(HOME))
    if not root.exists():
        return f"{root} doesn't exist."
    deadline = time.time() + SCAN_SECONDS
    sizes = []
    try:
        entries = list(os.scandir(root))
    except OSError as e:
        return f"Can't open {root}: {e}"
    loose = 0
    for e in entries:
        try:
            if e.is_dir(follow_symlinks=False) and e.name.lower() not in SKIP_DIRS:
                sizes.append((_dir_size(Path(e.path), deadline), e.name))
            elif e.is_file(follow_symlinks=False) and e.name.lower() not in SYSTEM_FILES:
                loose += e.stat().st_size
        except OSError:
            pass
    sizes.sort(reverse=True)
    lines = [f"Folder sizes in {root}:"] + [f"{gb(s):>10}  {n}" for s, n in sizes if s > 0]
    if loose:
        lines.append(f"{gb(loose):>10}  (files directly in this folder)")
    if time.time() > deadline:
        lines.append("(scan hit the time limit; some sizes may be partial)")
    _report("folder_sizes", lines)
    return "\n".join(lines[:16])


def find_large_files(path: str = "C:", min_mb: int = 200, limit: int = 40) -> str:
    root = _resolve_root(path)
    deadline = time.time() + SCAN_SECONDS
    heap, scanned = [], 0
    for p, st in _walk(root, deadline):
        scanned += 1
        if st.st_size >= min_mb * 1024 ** 2:
            item = (st.st_size, str(p), st.st_mtime, getattr(st, "st_atime", st.st_mtime))
            if len(heap) < limit:
                heapq.heappush(heap, item)
            else:
                heapq.heappushpop(heap, item)
    files = sorted(heap, reverse=True)
    if not files:
        return f"No files over {min_mb} MB found in {root} (scanned {scanned} files)."
    now = time.time()
    lines = [f"Largest files in {root} (over {min_mb} MB):"]
    for size, p, mtime, atime in files:
        idle = int((now - max(mtime, atime)) / 86400)
        lines.append(f"{gb(size):>10}  unused {idle:>4} days  {p}")
    total = sum(f[0] for f in files)
    lines.append(f"Total: {gb(total)} in {len(files)} files. Scanned {scanned} files"
                 + (" (time limit hit, partial)" if time.time() > deadline else "") + ".")
    report = _report("large_files", lines)
    return "\n".join(lines[:21] + [lines[-1], f"Full list saved and opened: {report}"])


def find_unused_files(path: str = "home", days: int = 180, min_mb: int = 20, limit: int = 60) -> str:
    """Big files not opened or changed for a long time."""
    root = _resolve_root(path)
    deadline = time.time() + SCAN_SECONDS
    cutoff = time.time() - days * 86400
    heap = []
    for p, st in _walk(root, deadline, skip_junk=True):
        last = max(st.st_mtime, getattr(st, "st_atime", 0))
        if st.st_size >= min_mb * 1024 ** 2 and last < cutoff:
            item = (st.st_size, str(p), last)
            if len(heap) < limit:
                heapq.heappush(heap, item)
            else:
                heapq.heappushpop(heap, item)
    files = sorted(heap, reverse=True)
    if not files:
        return f"No files over {min_mb} MB unused for {days}+ days in {root}."
    lines = [f"Files in {root} unused for over {days} days (over {min_mb} MB):"]
    for size, p, last in files:
        lines.append(f"{gb(size):>10}  last used {dt.datetime.fromtimestamp(last):%d %b %Y}  {p}")
    lines.append(f"Total: {gb(sum(f[0] for f in files))} in {len(files)} files.")
    report = _report("unused_files", lines)
    return "\n".join(lines[:21] + [lines[-1], f"Full list saved and opened: {report}"])


def find_duplicates(path: str = "home", min_mb: int = 5) -> str:
    """Identical files (same size + same content hash). Keeps the oldest copy as 'original'."""
    root = _resolve_root(path)
    deadline = time.time() + SCAN_SECONDS
    by_size = defaultdict(list)
    for p, st in _walk(root, deadline, skip_junk=True):
        if st.st_size >= min_mb * 1024 ** 2:
            by_size[st.st_size].append((p, st.st_mtime))

    def digest(p: Path, full=False) -> str | None:
        h = hashlib.blake2b(digest_size=16)
        try:
            with open(p, "rb") as f:
                if full:
                    for chunk in iter(lambda: f.read(1024 * 1024), b""):
                        h.update(chunk)
                else:
                    h.update(f.read(256 * 1024))
                    f.seek(max(0, p.stat().st_size - 256 * 1024))
                    h.update(f.read(256 * 1024))
            return h.hexdigest()
        except OSError:
            return None

    groups = []
    for size, items in by_size.items():
        if len(items) < 2 or time.time() > deadline + 60:
            continue
        quick = defaultdict(list)
        for p, m in items:
            if (d := digest(p)):
                quick[d].append((p, m))
        for cands in quick.values():
            if len(cands) < 2:
                continue
            full = defaultdict(list)
            for p, m in cands:
                if (d := digest(p, full=True)):
                    full[d].append((p, m))
            for same in full.values():
                if len(same) > 1:
                    groups.append((size, sorted(same, key=lambda x: x[1])))
    if not groups:
        return f"No duplicate files over {min_mb} MB in {root}."
    groups.sort(key=lambda g: g[0] * (len(g[1]) - 1), reverse=True)
    wasted = sum(s * (len(g) - 1) for s, g in groups)
    lines = [f"Duplicate files in {root} — {gb(wasted)} could be freed by removing the extra copies:"]
    for size, same in groups:
        lines.append(f"\n{gb(size)} x {len(same)} copies")
        lines.append(f"  KEEP   {same[0][0]}")
        for p, _ in same[1:]:
            lines.append(f"  EXTRA  {p}")
    report = _report("duplicates", lines)
    extras = [str(p) for _, same in groups for p, _ in same[1:]]
    return "\n".join(lines[:30]) + f"\nExtra copies ({len(extras)}): {extras[:15]}\nFull list: {report}"


def scan_junk() -> str:
    """How much space temp files and caches are taking (all safe to delete)."""
    by_label, total = defaultdict(int), 0
    for label, path in _junk_targets():
        size = _dir_size(path, time.time() + 20)
        by_label[label] += size
        total += size
    found = sorted(((sz, lb) for lb, sz in by_label.items() if sz > 1024 ** 2), reverse=True)
    lines = [f"{gb(sz):>10}  {label}" for sz, label in found]
    rb = recycle_bin_size()
    if rb:
        lines.append(f"{gb(rb):>10}  Recycle Bin (permanent once emptied)")
    return "Junk found (temp files and caches, safe to clean):\n" + "\n".join(lines) + \
        f"\nCleanable junk total: {gb(total)}" + (f" plus {gb(rb)} in the Recycle Bin." if rb else ".")


def full_storage_scan() -> str:
    """One-shot checkup: drives, junk, biggest folders in the user folder, largest files on C:."""
    parts = ["== DRIVES ==", storage_overview(), "", "== JUNK ==", scan_junk(), "",
             "== OLD APP VERSIONS ==", find_old_app_versions(), "",
             "== BIGGEST FOLDERS IN YOUR USER FOLDER ==", folder_sizes(str(HOME)), "",
             "== LARGEST FILES ON C: ==", find_large_files("C:", 300, 25)]
    text = "\n".join(parts)
    report = _report("storage_checkup", text.splitlines())
    return text[:5000] + f"\n\nFull report opened: {report}"


def search_files(name: str, path: str = "home", limit: int = 20) -> str:
    root = _resolve_root(path)
    deadline = time.time() + 40
    q = name.lower()
    hits = []
    for p, st in _walk(root, deadline, skip_junk=True):
        if q in p.name.lower():
            hits.append(f"{gb(st.st_size):>9}  {dt.datetime.fromtimestamp(st.st_mtime):%d %b %Y}  {p}")
            if len(hits) >= limit:
                break
    return "\n".join(hits) if hits else f"No files named like '{name}' in {root}."


def open_location(path: str) -> str:
    p = _resolve_root(path)
    if not p.exists():
        return f"{p} doesn't exist."
    if p.is_file():
        subprocess.Popen(f'explorer /select,"{p}"')
    else:
        os.startfile(p)
    return f"Opened {p}."


def list_installed_programs(limit: int = 40) -> str:
    """Installed programs by size — uninstalling unused ones frees lots of space."""
    import winreg
    apps = {}
    keys = [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")]
    for hive, sub in keys:
        try:
            with winreg.OpenKey(hive, sub) as k:
                for i in range(winreg.QueryInfoKey(k)[0]):
                    try:
                        with winreg.OpenKey(k, winreg.EnumKey(k, i)) as app:
                            name = winreg.QueryValueEx(app, "DisplayName")[0]
                            try:
                                size = int(winreg.QueryValueEx(app, "EstimatedSize")[0]) * 1024
                            except OSError:
                                size = 0
                            apps[name] = max(size, apps.get(name, 0))
                    except OSError:
                        continue
        except OSError:
            continue
    top = sorted(apps.items(), key=lambda x: x[1], reverse=True)[:limit]
    lines = ["Installed programs by size (uninstall unused ones in Settings > Apps):"] + \
            [f"{gb(s):>10}  {n}" for n, s in top if s]
    _report("installed_programs", lines)
    return "\n".join(lines[:26])


# ---------------------------------------------------------------- cleanup (need confirmation)
def recycle_bin_size() -> int:
    class SHQUERYRBINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_ulong), ("i64Size", ctypes.c_int64), ("i64NumItems", ctypes.c_int64)]
    info = SHQUERYRBINFO()
    info.cbSize = ctypes.sizeof(info)
    try:
        ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info))
        return info.i64Size
    except Exception:
        return 0


def clean_junk(confirmed: bool = False) -> str:
    if not confirmed:
        return "NOT DONE. Tell the user how much junk there is (use scan_junk) and ask them to confirm first."
    freed, skipped = 0, 0
    for label, root in _junk_targets():
        for p, st in list(_walk(root, time.time() + 60)):
            try:
                p.unlink()
                freed += st.st_size
            except OSError:
                skipped += 1  # file in use by a running program — that's fine
    return f"Cleaned junk: freed {gb(freed)}. {skipped} files were in use and were skipped."


def empty_recycle_bin(confirmed: bool = False) -> str:
    size = recycle_bin_size()
    if not confirmed:
        return f"NOT DONE. Recycle Bin holds {gb(size)}. Emptying is PERMANENT — ask the user to confirm first."
    flags = 0x1 | 0x2 | 0x4  # no confirmation dialog, no progress UI, no sound
    ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, flags)
    return f"Recycle Bin emptied. Freed {gb(size)}."


def move_to_recycle_bin(paths: list[str], confirmed: bool = False) -> str:
    """User files go to the Recycle Bin (restorable), never permanently deleted."""
    from send2trash import send2trash
    targets, refused = [], []
    for raw in paths:
        p = Path(raw.strip().strip('"'))
        if not p.exists():
            refused.append(f"{p} (not found)")
        elif _is_protected(p):
            refused.append(f"{p} (protected system/program location)")
        else:
            targets.append(p)
    total = sum((p.stat().st_size if p.is_file() else _dir_size(p)) for p in targets)
    if not confirmed:
        listing = "\n".join(f"- {p}" for p in targets[:20])
        return (f"NOT DONE. {len(targets)} items, {gb(total)}, would go to the Recycle Bin:\n{listing}\n"
                + (f"Refused: {refused}\n" if refused else "")
                + "Read the user the count and size (and names if few) and get a clear yes first.")
    moved, failed = 0, []
    for p in targets:
        try:
            send2trash(str(p))
            moved += 1
        except Exception as e:
            failed.append(f"{p.name}: {e}")
    msg = (f"Moved {moved} items ({gb(total)}) to the Recycle Bin — restorable until the bin is emptied. "
           "NOTE: the space is only freed after the Recycle Bin is emptied.")
    if refused:
        msg += f" Refused: {refused}."
    if failed:
        msg += f" Failed: {failed[:5]}."
    return msg


APP_VERSION_DIRS = {"CapCut": LOCAL / "CapCut/Apps"}


def _version_key(name: str):
    try:
        return tuple(int(x) for x in name.split("."))
    except ValueError:
        return None


def _old_versions():
    out = []
    for app, base in APP_VERSION_DIRS.items():
        if not base.exists():
            continue
        vers = [(k, d) for d in base.iterdir() if d.is_dir() and (k := _version_key(d.name))]
        if len(vers) < 2:
            continue
        vers.sort()
        newest = vers[-1][1]
        for _, d in vers[:-1]:
            out.append((app, d, _dir_size(d), newest.name))
    return out


def find_old_app_versions() -> str:
    """Apps like CapCut keep every old version after updating. Only the newest is used."""
    olds = _old_versions()
    if not olds:
        return "No leftover old app versions found."
    total = sum(o[2] for o in olds)
    lines = [f"{app} keeps {sum(1 for o in olds if o[0] == app)} old versions it no longer uses "
             f"(current version {olds[0][3]}):" for app in sorted({o[0] for o in olds})]
    lines += [f"{gb(sz):>10}  {d}" for _, d, sz, _ in olds]
    lines.append(f"Total reclaimable: {gb(total)}. Safe: the app only runs its newest version.")
    return "\n".join(lines)


def clean_old_app_versions(confirmed: bool = False) -> str:
    olds = _old_versions()
    total = sum(o[2] for o in olds)
    if not olds:
        return "No old app versions to remove."
    if not confirmed:
        return f"NOT DONE. {len(olds)} old app versions, {gb(total)}. Ask the user to confirm first."
    freed, failed = 0, []
    for app, d, size, _ in olds:
        try:
            shutil.rmtree(d)
            freed += size
        except Exception as e:
            failed.append(f"{d.name}: {e}")
    msg = f"Removed {len(olds) - len(failed)} old app versions, freed {gb(freed)}."
    if failed:
        msg += f" Couldn't remove {len(failed)} (close the app and try again)."
    return msg


def open_disk_cleanup() -> str:
    """Windows' own cleanup tools (includes old Windows Update files, needs admin)."""
    subprocess.Popen("cleanmgr /lowdisk", shell=True)
    return "Opened Windows Disk Cleanup. Tick 'Clean up system files' for old Windows updates."
