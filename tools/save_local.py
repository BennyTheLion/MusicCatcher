"""Five-second local filename selection and non-overwriting MP3 save."""
from pathlib import Path
import os
import re
import shutil


def normalize_filename(value):
    name = value.strip()
    if not name.lower().endswith(".mp3"):
        name += ".mp3"
    stem = name[:-4]
    reserved = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
    reserved.update(f"{prefix}{i}" for prefix in ("COM", "LPT") for i in "123456789¹²³")
    if (not stem.strip(" .") or stem.endswith((" ", ".")) or
            re.search(r'[\\/:*?"<>|\x00-\x1f\x7f]', name) or
            stem.split(".")[0].rstrip().upper() in reserved or
            len(name) > 180 or len(name.encode("utf-8")) > 240):
        raise ValueError("Enter a valid MP3 filename")
    return name


def choose_name(folder, filename):
    import tkinter as tk
    from tkinter import messagebox
    root = tk.Tk()
    root.title("MusicCatcher - Save MP3")
    root.geometry("600x280")
    root.attributes("-topmost", True)
    result = []
    timer = None
    remaining = 5
    tk.Label(root, text="Save MP3", font=("Arial", 18, "bold")).pack(pady=10)
    name = tk.StringVar(value=filename)
    entry = tk.Entry(root, textvariable=name, width=60)
    entry.pack(pady=5)
    entry.select_range(0, tk.END)
    entry.focus_force()
    tk.Label(root, text=f"Destination: {folder}", wraplength=550).pack(pady=12)
    status = tk.Label(root, text="Automatic save in 5 seconds")
    status.pack()
    def save():
        try:
            result.append(normalize_filename(name.get()))
        except ValueError as exc:
            messagebox.showerror("Invalid name", str(exc), parent=root)
            return
        root.destroy()
    def count():
        nonlocal timer, remaining
        timer = None
        remaining -= 1
        if remaining == 0:
            save()
        else:
            status.config(text=f"Automatic save in {remaining} seconds")
            timer = root.after(1000, count)
    def edit(*_):
        nonlocal timer
        if timer is not None:
            root.after_cancel(timer)
            timer = None
        status.config(text="Name changed. Press Save MP3.")
    name.trace_add("write", edit)
    tk.Button(root, text="Save MP3", command=save).pack(pady=8)
    tk.Button(root, text="Cancel", command=root.destroy).pack()
    root.bind("<Return>", lambda _: save())
    timer = root.after(1000, count)
    root.mainloop()
    return result[0] if result else None


def copy_unique(source, folder, filename):
    """Exclusive creation prevents overwriting even with concurrent saves."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    name = normalize_filename(filename)
    for idx in range(10000):
        path = folder / (name if idx == 0 else f"{Path(name).stem} ({idx}).mp3")
        try:
            out = path.open("xb")
        except FileExistsError:
            continue
        try:
            with out, Path(source).open("rb") as src:
                shutil.copyfileobj(src, out)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return path.resolve()
    raise RuntimeError("Too many duplicate filenames")


def notify_saved(path):
    from tkinter import Tk, messagebox
    root = Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
        messagebox.showinfo("MusicCatcher - Saved", f"MP3 saved to:\n{path}", parent=root)
    finally:
        root.destroy()
