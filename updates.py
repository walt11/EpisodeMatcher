"""Native updater for the packaged macOS application."""
import ctypes
from pathlib import Path
import sys
import time
import tkinter as tk
from tkinter import messagebox

VERSION = "2.1.0"
BUILD = 20100


def start():
    bridge = Path(sys.executable).parent.parent / "Frameworks" / "EMUpdates.dylib"
    library = ctypes.CDLL(str(bridge))
    for name in ("EMBusy", "EMSetAutomatic", "EMCheck", "EMProbe"):
        function = getattr(library, name)
        function.restype = None
        function.argtypes = [ctypes.c_int] if name in ("EMBusy", "EMSetAutomatic") else []
    if not library.EMStart():
        raise RuntimeError("Sparkle could not start")
    return library


def install_menu(root):
    bar = tk.Menu(root)
    apple = tk.Menu(bar, name="apple", tearoff=False)
    bar.add_cascade(menu=apple, label="Episode Matcher")
    apple.add_command(label="About Episode Matcher", command=lambda: messagebox.showinfo(
        "Episode Matcher", f"Episode Matcher {VERSION} ({BUILD})\nApple Silicon", parent=root))
    try:
        library = start()
    except (OSError, RuntimeError, AttributeError):
        library = None
    def check():
        if library:
            library.EMCheck()
        else:
            messagebox.showerror("Updates unavailable", "Reinstall Episode Matcher from GitHub Releases.", parent=root)
    apple.add_command(label="Check for Updates…", command=check)
    if library:
        enabled = tk.BooleanVar(root, bool(library.EMAutomatic()))
        apple.add_checkbutton(label="Automatically Check for Updates", variable=enabled,
                              command=lambda: library.EMSetAutomatic(enabled.get()))
    edit = tk.Menu(bar, name="edit", tearoff=False)
    bar.add_cascade(menu=edit, label="Edit")
    for action, key in (("Cut", "X"), ("Copy", "C"), ("Paste", "V"), ("Select All", "A")):
        edit.add_command(label=action, accelerator="Command+" + key,
                         command=lambda event=action.replace(" ", ""):
                         root.focus_get() and root.focus_get().event_generate(f"<<{event}>>"))
    root.configure(menu=bar)

    def busy(flag):
        apple.entryconfigure(1, state="disabled" if flag else "normal")
        if library:
            library.EMBusy(flag)
    return busy


def probe(root):
    library = start()
    library.EMProbe()
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        root.update()
        result = library.EMResult()
        if result > 0:
            print("Sparkle:", "current" if result == 1 else "update available", flush=True)
            return 0
        if result < 0:
            break
        time.sleep(0.02)
    return 1
