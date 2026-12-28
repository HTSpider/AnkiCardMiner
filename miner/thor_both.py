"""The window Thor Hub opens for the Thor: one or both screens (stacked like the device), or none at all for sound
only, with a sound bar along the bottom (mute, volume, and where the sound is playing).

scrcpy shows one screen per window, so this opens borderless scrcpy windows and tucks them inside its own window
(Windows lets a window adopt another program's window as a child). Mouse and keyboard still go straight to each
screen. Resizing keeps the screens in proportion; closing closes everything, sound included.

Run by Thor Hub: thor_both.py <serial> <control 0/1> <sound 0/1> <title> [<screen id> <screen size>]...
With no screens it plays the Thor's sound on this PC, nothing else.
It prints one line when it's ready ("ok ...") or couldn't start ("error ...").
"""
import ctypes
import os
import queue
import re
import sys
import threading
import time
import tkinter as tk
from ctypes import wintypes

import thor_link as link

GAP = 6
BAR = 40
BACKGROUND = "#000000"
BAR_BACKGROUND = "#17181c"
TEXT, DIM, ACCENT = "#e8e8ec", "#8b8d96", "#7aa2ff"
HERE = os.path.dirname(os.path.abspath(__file__))

user32 = ctypes.windll.user32
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.SetParent.argtypes = [wintypes.HWND, wintypes.HWND]
user32.MoveWindow.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.BOOL]
GWL_STYLE, GWL_EXSTYLE = -16, -20
WS_CHILD, WS_VISIBLE, WS_POPUP, WS_CAPTION, WS_THICKFRAME = 0x40000000, 0x10000000, 0x80000000, 0x00C00000, 0x00040000
WS_EX_APPWINDOW, WS_EX_TOOLWINDOW = 0x00040000, 0x00000080


def adopt(child, parent):
    """Makes another program's window part of ours: no frame, no taskbar button of its own."""
    style = user32.GetWindowLongPtrW(child, GWL_STYLE)
    user32.SetWindowLongPtrW(child, GWL_STYLE, (style & ~(WS_POPUP | WS_CAPTION | WS_THICKFRAME)) | WS_CHILD | WS_VISIBLE)
    ex = user32.GetWindowLongPtrW(child, GWL_EXSTYLE)
    user32.SetWindowLongPtrW(child, GWL_EXSTYLE, (ex & ~WS_EX_APPWINDOW) | WS_EX_TOOLWINDOW)
    user32.SetParent(child, parent)


class SoundBar:
    """Mute, volume and where the sound is. While any Thor window plays sound on this PC, it sets that sound's
    Windows volume (the Thor's speakers are quiet then); otherwise the Thor's own media volume."""

    def __init__(self, root, serial):
        self.root, self.serial = root, serial
        self.where, self.most, self.dragged, self.thor_before_mute = None, 100, 0.0, None
        self.answers = queue.Queue()  # the Thor's volume, read in the background (Tk mustn't be touched there)
        self.frame = tk.Frame(root, background=BAR_BACKGROUND, height=BAR, highlightthickness=0, borderwidth=0)
        self.frame.pack(side="bottom", fill="x")
        self.frame.pack_propagate(False)
        self.mute = tk.Button(self.frame, text="🔊", width=3, command=self.toggle_mute, relief="flat", cursor="hand2",
                              background=BAR_BACKGROUND, foreground=TEXT, activebackground="#2a2c33",
                              activeforeground=TEXT, borderwidth=0, font=("Segoe UI Emoji", 12))
        self.mute.pack(side="left", padx=(8, 2))
        self.level = tk.IntVar(value=0)
        self.slider = tk.Scale(self.frame, from_=0, to=100, orient="horizontal", variable=self.level, showvalue=False,
                               command=self.moved, background=BAR_BACKGROUND, troughcolor="#2a2c33",
                               activebackground=ACCENT, highlightthickness=0, borderwidth=0, sliderrelief="flat",
                               sliderlength=16, width=10, length=220, cursor="hand2")
        self.slider.pack(side="left", padx=6, fill="x", expand=True)
        self.percent = tk.Label(self.frame, text="–", width=5, background=BAR_BACKGROUND, foreground=TEXT,
                                font=("Segoe UI", 10))
        self.percent.pack(side="left")
        self.place = tk.Label(self.frame, text="", background=BAR_BACKGROUND, foreground=DIM, font=("Segoe UI", 9))
        self.place.pack(side="left", padx=(4, 12))
        for scroller in (self.slider, self.frame, self.percent, self.place):
            scroller.bind("<MouseWheel>", self.wheel)
        self.refresh()
        self.collect()

    # ---- reading ----
    def refresh(self):
        """Every second or so: follows changes made elsewhere (the Thor's buttons, Thor Hub, Windows' mixer)."""
        if time.time() - self.dragged > 2:
            pc = link.pc_volume()
            if pc is not None:
                self.show("pc", pc, 100, link.pc_muted())
            else:
                threading.Thread(target=self.read_thor, daemon=True).start()
        self.root.after(1200, self.refresh)

    def read_thor(self):
        found = link.volume(self.serial)
        if found:
            self.answers.put(found)

    def collect(self):
        try:
            level, most = self.answers.get_nowait()
            self.show("thor", level, most, level == 0)
        except queue.Empty:
            pass
        self.root.after(150, self.collect)

    def show(self, where, level, most, muted):
        if time.time() - self.dragged <= 2:
            return
        self.where, self.most = where, most
        self.slider.configure(to=most)
        self.level.set(level)
        self.percent.configure(text=f"{round(level / most * 100)}%" if most else "–")
        self.place.configure(text="on this PC" if where == "pc" else "on the Thor")
        self.mute.configure(text="🔇" if muted else "🔊")

    # ---- changing ----
    def moved(self, value):
        if self.where is None:
            return
        self.dragged = time.time()
        level = int(float(value))
        self.percent.configure(text=f"{round(level / self.most * 100)}%" if self.most else "–")
        if self.where == "pc":
            link.set_pc_volume(level)
            if level and link.pc_muted():
                link.set_pc_mute(False)
            self.mute.configure(text="🔇" if level == 0 else "🔊")
        else:
            self.mute.configure(text="🔇" if level == 0 else "🔊")
            threading.Thread(target=link.set_volume, args=(self.serial, level), daemon=True).start()

    def wheel(self, event):
        step = max(1, self.most // 20) * (1 if event.delta > 0 else -1)
        self.level.set(max(0, min(self.most, self.level.get() + step)))
        self.moved(self.level.get())

    def toggle_mute(self):
        self.dragged = time.time()
        if self.where == "pc":
            muted = not link.pc_muted()
            link.set_pc_mute(muted)
            self.mute.configure(text="🔇" if muted else "🔊")
        elif self.where == "thor":
            if self.level.get() > 0:
                self.thor_before_mute = self.level.get()
                self.level.set(0)
            else:
                self.level.set(self.thor_before_mute or max(1, self.most // 2))
            self.moved(self.level.get())


def main():
    serial, control, sound, title = sys.argv[1:5]
    control, sound = control == "1", sound == "1"
    rest = sys.argv[5:]
    screens = [(int(rest[i]), rest[i + 1]) for i in range(0, len(rest) - 1, 2)]
    sizes = []
    for _, size in screens:
        found = re.match(r"(\d+)x(\d+)", size)
        sizes.append((int(found.group(1)), int(found.group(2))) if found else (1920, 1080))

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # real pixels, the same as scrcpy's windows
    except (AttributeError, OSError):
        pass
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AnkiCardMiner.ThorScreens")

    area = link.work_area()
    if screens:  # as big as fits on the screen, shaped like the screens stacked, plus the sound bar
        inner = link.stack_layout(sizes, area, gap=GAP, bar=BAR, fill=0.9)
        width = max(w for x, y, w, h in inner)
        height = sum(h for x, y, w, h in inner) + GAP * (len(inner) - 1) + BAR
    else:  # sound only: just the bar
        width, height = 460, BAR
    left = area[0] + ((area[2] - area[0]) - width) // 2
    top = area[1] + ((area[3] - area[1]) - height - 32) // 2 + 32

    root = tk.Tk()
    root.title(title)
    root.configure(background=BACKGROUND)
    root.geometry(f"{width}x{height}+{left}+{top}")
    if screens:
        root.minsize(240, 240)
    else:
        root.resizable(True, False)
    try:
        root.iconbitmap(os.path.join(HERE, "thor_hub.ico"))
    except tk.TclError:
        pass
    bar = SoundBar(root, serial)
    holder = tk.Frame(root, background=BACKGROUND, highlightthickness=0, borderwidth=0)
    if screens:
        holder.pack(fill="both", expand=True)
    root.update()
    parent = holder.winfo_id()

    children, notes = [], []
    if screens:
        # One after the other (at the same moment the Thor refuses the sound to one), out of sight until adopted.
        names = ["top", "bottom"] if len(screens) > 1 else [title.replace("AYN Thor ", "").replace(" screen", "")]
        for i, (display, _) in enumerate(screens):
            inside = f"{title} ({names[i] if i < len(names) else i} inside)"
            worked, message = link.show_screen(serial, display, control, sound and i == 0, inside,
                                               place=(-4000, -4000, 640, 360), bit_rate="12M" if i == 0 else "8M",
                                               borderless=True)
            hwnd = link.find_window(inside)
            for _ in range(100):  # the window may still be coming up on slow Wi-Fi
                if hwnd or not worked:
                    break
                time.sleep(0.15)
                hwnd = link.find_window(inside)
            if not worked or not hwnd:
                close_all()
                which = "The screen" if len(screens) == 1 else "The top" if i == 0 else "The bottom"
                print(f"error {which} screen didn't open. " + message, flush=True)
                root.destroy()
                return
            if "without sound" in message:
                notes.append("The sound didn't come through: the Thor wouldn't share it just now.")
            elif "PC only" in message:
                notes.append("The sound plays on this PC: the Thor's speakers are quiet until you close it.")
            adopt(hwnd, parent)
            children.append(hwnd)
        opened = "Both screens open in one window." if len(screens) > 1 else "Screen open."
    else:
        worked, message = link.listen(serial, title + " (sound)")
        if not worked:
            print("error " + message, flush=True)
            root.destroy()
            return
        opened = message

    def place(event=None):
        if not children:
            return
        w, h = holder.winfo_width(), holder.winfo_height()
        for hwnd, (x, y, cw, ch) in zip(children, link.stack_layout(sizes, (0, 0, w, h), gap=GAP, bar=0, fill=1.0)):
            user32.MoveWindow(hwnd, x, y, cw, ch, True)

    holder.bind("<Configure>", place)
    place()
    root.lift()
    root.focus_force()
    print("ok " + " ".join([opened] + notes), flush=True)

    def watch():
        """If a screen or the sound stops (the Thor left the Wi-Fi), close the window rather than leave half of it."""
        if any(p.poll() is not None for t, p in link.RUNNING.items()):
            close()
            return
        root.after(1000, watch)

    def close():
        close_all()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close)
    root.after(1000, watch)
    root.mainloop()


def close_all():
    for process in link.RUNNING.values():
        try:
            process.terminate()
        except OSError:
            pass


if __name__ == "__main__":
    main()
