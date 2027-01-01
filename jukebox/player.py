"""Prehravac: na kazdou pisen spusti mpv a pocka, az skonci."""
import json
import logging
import os
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)
FADE = 1.5  # sekund do ticha pri preskoceni


def mpv_volume(percent):
    """mpv hlasitost umocnuje na treti, 30 % by skoro nebylo slyset. Tohle to vyrovna."""
    return round(100 * (percent / 100) ** (1 / 3), 2)


class Player:
    def __init__(self, db, music, autoplay=True, command=("mpv",)):
        self.db, self.music, self.autoplay = db, Path(music), autoplay
        self.command = list(command)
        self.volume = int(db.get_setting("volume", 80))
        self.socket = os.path.join(tempfile.mkdtemp(prefix="jukebox-"), "mpv")
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.stopping = False
        self.paused = False
        self.play = None
        self.process = None
        self.skipped = False
        self._elapsed = 0.0
        self._since = None

    # --- ovladani --------------------------------------------------------

    def state(self):
        with self.lock:
            if not self.play:
                return None
            song = self.play["song"]
            elapsed = self._elapsed + (time.monotonic() - self._since if self._since else 0)
            return {"id": song["id"], "number": song["number"], "title": song["title"],
                    "artist": song["artist"], "duration": song["duration"],
                    "elapsed": elapsed, "source": self.play["source"]}

    def skip(self):
        with self.lock:
            process = self.process
            if not process or self.skipped:
                return False
            self.skipped = True
            paused = self.paused
        threading.Thread(target=self._fade_out, args=(process, paused), daemon=True).start()
        return True

    def _fade_out(self, process, paused):
        steps = 0 if paused else 15
        for step in range(steps, 0, -1):
            if process.poll() is not None:
                return
            self._mpv("set_property", "volume", mpv_volume(self.volume) * (step - 1) / steps)
            time.sleep(FADE / steps)
        process.terminate()

    def set_paused(self, paused):
        with self.lock:
            if paused == self.paused:
                return
            self.paused = paused
            if self.process:
                self._mpv("set_property", "pause", paused)
                if paused:
                    self._elapsed += time.monotonic() - (self._since or time.monotonic())
                    self._since = None
                else:
                    self._since = time.monotonic()
        self.wake.set()

    def set_volume(self, volume):
        self.volume = max(0, min(100, int(volume)))
        self.db.set_setting("volume", self.volume)
        if not self.skipped:
            self._mpv("set_property", "volume", mpv_volume(self.volume))

    def _mpv(self, *command):
        """mpv posloucha az chvilku po startu, proto par pokusu."""
        for _ in range(20):
            if not self.process or self.process.poll() is not None:
                return False
            try:
                with socket.socket(socket.AF_UNIX) as conn:
                    conn.settimeout(1)
                    conn.connect(self.socket)
                    conn.sendall(json.dumps({"command": list(command)}).encode() + b"\n")
                    conn.recv(1024)
                return True
            except OSError:
                time.sleep(0.05)
        log.warning("mpv neodpovida na %s", command)
        return False

    # --- smycka ----------------------------------------------------------

    def run(self):
        failures = 0
        while not self.stopping:
            self.wake.clear()
            play = None if self.paused else self.db.take_next(self.autoplay)
            if not play:
                self.wake.wait(5)
                continue
            failed = self._play(play)
            self.db.playback_ended(play, failed)
            failures = failures + 1 if failed else 0
            if failed:
                log.error("Nejde prehrat %s", play["song"]["path"])
                # Kdyz selze vic pisni po sobe, chyba je nejspis ve zvuku.
                self.wake.wait(30 if failures >= 3 else 1)

    def _play(self, play):
        """Vrati True, kdyz se pisen nepodarilo prehrat."""
        song = play["song"]
        log.info("Hraje %s: %s - %s (%s)", song["number"], song["artist"], song["title"], play["source"])
        command = self.command + [
            "--no-config", "--no-video", "--no-terminal", "--no-ytdl", "--load-scripts=no",
            f"--volume={mpv_volume(self.volume)}", f"--input-ipc-server={self.socket}",
            "--", str(self.music / song["path"])]
        with self.lock:
            if self.stopping:
                return False
            try:
                process = subprocess.Popen(command, stdin=subprocess.DEVNULL)
            except OSError as error:
                log.error("mpv nejde spustit: %s", error)
                return True
            self.process, self.play, self.skipped = process, play, False
            self._elapsed, self._since = 0.0, time.monotonic()
            if self.paused:  # pauza prisla mezi vyberem a startem
                self._mpv("set_property", "pause", True)
                self._since = None
        code = process.wait()
        with self.lock:
            self.process = self.play = self._since = None
            return code != 0 and not self.skipped and not self.stopping

    def stop(self):
        self.stopping = True
        self.wake.set()
        with self.lock:
            if self.process:
                self.process.terminate()
