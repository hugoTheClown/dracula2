"""Hlida slozku s hudbou, zapisuje pisne do databaze a denne ji zalohuje."""
import datetime
import logging
import os
import re
import threading
import time
from pathlib import Path

import mutagen

log = logging.getLogger(__name__)
EXTENSIONS = {".mp3", ".flac", ".ogg", ".opus", ".m4a", ".wav"}
KEEP_BACKUPS = 14


def read_song(path):
    """Nazev, interpret a delka z tagu; kdyz chybi, tak z nazvu souboru."""
    stem = path.stem
    info = {"title": "", "artist": "", "album": "", "duration": 0}
    try:
        audio = mutagen.File(path, easy=True)
        if audio is not None:
            info["duration"] = float(getattr(audio.info, "length", 0) or 0)
            for key in ("title", "artist", "album"):
                try:
                    info[key] = str((audio.tags or {}).get(key, [""])[0]).strip()
                except (KeyError, IndexError, ValueError):
                    pass  # napr. WAV nezna jednoducha jmena tagu
    except Exception as error:  # poskozeny soubor nesmi zastavit cely import
        log.warning("Nejdou precist tagy %s: %s", path, error)
    if not info["title"]:
        match = re.match(r"(.+?) - (.+)", stem)
        if match:
            info["artist"] = info["artist"] or match[1].strip()
            info["title"] = match[2].strip()
        else:
            info["title"] = stem
    # 125.mp3 dostane cislo 125, stejne jako v prvni verzi jukeboxu
    info["number"] = int(stem) if re.fullmatch(r"[1-9][0-9]{2}", stem) else None
    return info


class Library:
    def __init__(self, db, music, backup_dir):
        self.db, self.music, self.backup_dir = db, Path(music), Path(backup_dir)
        self.lock = threading.Lock()

    def scan(self, min_age=10):
        """min_age: soubor, ktery se mozna jeste kopiruje, se necha na priste."""
        with self.lock:
            known, found = self.db.paths(), set()
            for root, dirs, files in os.walk(self.music):
                dirs[:] = sorted(d for d in dirs if not d.startswith("."))
                for name in sorted(files):
                    path = Path(root, name)
                    if name.startswith(".") or path.suffix.lower() not in EXTENSIONS:
                        continue
                    relative = str(path.relative_to(self.music))
                    try:
                        relative.encode("utf-8")
                        age = time.time() - path.stat().st_mtime
                    except (UnicodeEncodeError, OSError):
                        log.warning("Preskakuji %r", relative)
                        continue
                    found.add(relative)
                    if relative not in known and not 0 <= age < min_age:
                        if self.db.add_song(relative, **read_song(path)) is None:
                            log.warning("Neni volne cislo pro %s", relative)
                        else:
                            log.info("Nova pisen: %s", relative)
            for relative, active in known.items():
                if active != (relative in found):
                    self.db.set_active(relative, relative in found)

    def add_file(self, path):
        with self.lock:
            return self.db.add_song(str(path.relative_to(self.music)), **read_song(path))

    def delete(self, song_id, trash):
        """Presune soubor do kose a pisen smaze. Vrati ok, unknown nebo playing."""
        with self.lock, self.db.lock:  # aby pisen mezitim nezacala hrat
            song = self.db.song(song_id)
            if not song or not song["active"]:
                return "unknown"
            if self.db.playing_id == song_id:
                return "playing"
            source = self.music / song["path"]
            target = Path(trash, source.name)
            count = 1
            while target.exists():
                count += 1
                target = Path(trash, f"{source.stem} ({count}){source.suffix}")
            try:
                source.rename(target)
            except FileNotFoundError:
                pass  # soubor uz nekdo smazal rucne
            self.db.delete_song(song_id)
            log.info("Smazana pisen %s: %s", song["number"], song["path"])
            return "ok"

    def daily_backup(self):
        target = self.backup_dir / f"jukebox-{datetime.date.today()}.db"
        if not target.exists():
            part = target.with_suffix(".part")
            part.unlink(missing_ok=True)
            self.db.backup(part)
            part.rename(target)
            for old in sorted(self.backup_dir.glob("jukebox-*.db"))[:-KEEP_BACKUPS]:
                old.unlink()

    def run(self, stop, interval=60):
        while not stop.is_set():
            for job in (self.scan, self.daily_backup):
                try:
                    job()
                except Exception:
                    log.exception("Chyba v %s", job.__name__)
            stop.wait(interval)
