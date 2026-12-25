"""Iron-Man style HUD: a small always-on-top arc reactor that shows what Jarvis is doing.

  dim cyan   = waiting      bright cyan = listening
  amber spin = thinking     blue pulse  = speaking
Click the reactor to talk (or interrupt). Drag to move. Right-click for menu.
"""
import math
import queue
import time
import tkinter as tk

COLORS = {"idle": "#0e6b7a", "listening": "#38f2ff", "thinking": "#ffb43b", "speaking": "#4aa8ff", "tool": "#b77bff"}
LABELS = {"idle": "Say \"Hey Jarvis\"  •  Ctrl+Alt+J", "listening": "Listening…", "thinking": "Thinking…",
          "speaking": "Speaking  •  Esc to stop", "tool": "Working on it…"}
W, H = 340, 400
BG = "#05080d"


class HUD:
    def __init__(self, on_click, on_quit):
        self.q: queue.Queue = queue.Queue()
        self.state, self.you, self.jarvis = "idle", "", ""
        self.on_click, self.on_quit = on_click, on_quit
        self.root = tk.Tk()
        r = self.root
        r.title("J.A.R.V.I.S.")
        r.overrideredirect(True)
        r.attributes("-topmost", True)
        r.attributes("-alpha", 0.93)
        r.configure(bg=BG)
        sw, sh = r.winfo_screenwidth(), r.winfo_screenheight()
        r.geometry(f"{W}x{H}+{sw - W - 20}+{sh - H - 60}")

        self.c = tk.Canvas(r, width=W, height=H, bg=BG, highlightthickness=0)
        self.c.pack()
        self.c.bind("<Button-1>", self._press)
        self.c.bind("<B1-Motion>", self._drag)
        self.c.bind("<ButtonRelease-1>", self._release)
        menu = tk.Menu(r, tearoff=0, bg="#111", fg="#cfe", activebackground="#0e6b7a")
        menu.add_command(label="Talk to Jarvis", command=self.on_click)
        menu.add_command(label="Hide for 10 minutes", command=lambda: (r.withdraw(), r.after(600000, r.deiconify)))
        menu.add_separator()
        menu.add_command(label="Quit Jarvis", command=self._quit)
        self.c.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))
        self._drag_start = None
        self._moved = False
        self.t0 = time.time()

    # thread-safe update from the voice loop
    def update(self, state=None, you=None, jarvis=None):
        self.q.put((state, you, jarvis))

    def _press(self, e):
        self._drag_start, self._moved = (e.x, e.y), False

    def _drag(self, e):
        if self._drag_start:
            dx, dy = e.x - self._drag_start[0], e.y - self._drag_start[1]
            if abs(dx) + abs(dy) > 3:
                self._moved = True
                self.root.geometry(f"+{self.root.winfo_x() + dx}+{self.root.winfo_y() + dy}")

    def _release(self, e):
        if not self._moved and (e.x - W / 2) ** 2 + (e.y - 140) ** 2 < 110 ** 2:
            self.on_click()
        self._drag_start = None

    def _quit(self):
        self.on_quit()
        self.root.destroy()

    def _draw(self):
        c, t = self.c, time.time() - self.t0
        c.delete("all")
        col = COLORS.get(self.state, COLORS["idle"])
        cx, cy = W / 2, 140
        speed = {"thinking": 4.0, "tool": 3.0, "listening": 1.5, "speaking": 1.2}.get(self.state, 0.4)
        pulse = (math.sin(t * (6 if self.state in ("listening", "speaking") else 2)) + 1) / 2

        c.create_text(cx, 22, text="J . A . R . V . I . S .", fill=col, font=("Consolas", 13, "bold"))
        # outer glow rings
        for i, rad in enumerate((108, 100)):
            c.create_oval(cx - rad, cy - rad, cx + rad, cy + rad, outline=col, width=1 + (i == 0) * pulse * 2)
        # rotating segmented arcs
        for k in range(3):
            start = (t * 60 * speed + k * 120) % 360
            c.create_arc(cx - 90, cy - 90, cx + 90, cy + 90, start=start, extent=70, style="arc", outline=col, width=4)
        for k in range(6):
            start = (-t * 90 * speed + k * 60) % 360
            c.create_arc(cx - 70, cy - 70, cx + 70, cy + 70, start=start, extent=30, style="arc", outline=col, width=2)
        # core
        core = 30 + pulse * (14 if self.state in ("listening", "speaking") else 5)
        c.create_oval(cx - core, cy - core, cx + core, cy + core, fill=col, outline="")
        c.create_oval(cx - 16, cy - 16, cx + 16, cy + 16, fill="#e9fdff", outline="")

        c.create_text(cx, 262, text=LABELS.get(self.state, ""), fill=col, font=("Segoe UI", 10))
        if self.you:
            c.create_text(18, 290, anchor="nw", width=W - 36, fill="#8aa0b0", font=("Segoe UI", 9),
                          text="YOU:  " + self.you[:140])
        if self.jarvis:
            c.create_text(18, 330, anchor="nw", width=W - 36, fill="#d8f6ff", font=("Segoe UI", 9),
                          text="JARVIS:  " + self.jarvis[:200])

    def _tick(self):
        try:
            while True:
                state, you, jarvis = self.q.get_nowait()
                if state:
                    self.state = state
                if you is not None:
                    self.you, self.jarvis = you, ""
                if jarvis is not None:
                    self.jarvis = jarvis
        except queue.Empty:
            pass
        self._draw()
        self.root.after(33, self._tick)

    def run(self):
        self._tick()
        self.root.mainloop()
