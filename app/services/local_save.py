"""Local Windows-only save in the configured Downloads known folder."""
import os
from pathlib import Path
import shutil

def enabled():
    return os.name == "nt" and os.getenv("MUSICCATCHER_LOCAL_SAVE","false").lower()=="true"

def download_dir():
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
                value, _ = winreg.QueryValueEx(key, "{374DE290-123F-4565-9164-39C4925E467B}")
                return Path(os.path.expandvars(value))
        except OSError:
            pass
    return Path.home()/"Downloads"

def save(source, folder, filename):
    from app.services.library import download_filename
    name = download_filename(filename)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    stem = Path(name).stem
    for i in range(1000):
        target = folder / (name if i==0 else f"{stem} ({i}).mp3")
        try:
            out = target.open("xb")
        except FileExistsError:
            continue
        try:
            with out, Path(source).open("rb") as f:
                shutil.copyfileobj(f,out)
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        return target.resolve()
    raise RuntimeError("Too many duplicate files")
