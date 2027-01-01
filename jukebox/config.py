"""Nastaveni a cesty k datum."""
import configparser
import os
import secrets
from pathlib import Path


class Config:
    def __init__(self, home=None):
        self.home = Path(home or os.environ.get("JUKEBOX_HOME") or Path.home() / "jukebox")
        self.music = self.home / "music"
        self.backup = self.home / "backup"
        self.trash = self.home / "smazane"
        self.db = self.home / "jukebox.db"
        for directory in (self.home, self.music, self.backup, self.trash):
            directory.mkdir(parents=True, exist_ok=True)

        ini = configparser.ConfigParser()
        ini.read(self.home / "config.ini", encoding="utf-8")
        self.cooldown = int(ini.getfloat("jukebox", "cooldown_minutes", fallback=15) * 60)
        self.max_queue = ini.getint("jukebox", "max_queue", fallback=50)
        self.autoplay = ini.getboolean("jukebox", "autoplay", fallback=True)
        self.serial_port = ini.get("serial", "port", fallback="auto").strip()
        self.serial_baud = ini.getint("serial", "baud", fallback=9600)
        self.speaker = ini.get("speaker", "host", fallback="").strip()
        self.host = ini.get("web", "host", fallback="127.0.0.1")
        self.port = ini.getint("web", "port", fallback=8080)
        self.max_upload = ini.getint("web", "max_upload_mb", fallback=100) * 1024 * 1024

    def secret_key(self):
        """Klic pro podepisovani prihlaseni, vznikne pri prvnim spusteni."""
        path = self.home / "secret.key"
        if not path.exists():
            write_private(path, secrets.token_hex(32))
        return path.read_text().strip()

    @property
    def password_file(self):
        return self.home / "password.key"


def write_private(path, text):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(text + "\n")
