"""Databaze pisni a pravidla fronty.

Pravidla:
  * fronta hraje v poradi zadani, prioritni pisne jdou pred ostatni
  * pisen, ktera hraje, ceka ve fronte nebo nedavno hrala, nejde vybrat
  * z prazdne fronty se vybere nahodna pisen s nejmensim poctem prehrani
"""
import sqlite3
import threading
import time
import unicodedata

SCHEMA = """
CREATE TABLE IF NOT EXISTS songs (
    id          INTEGER PRIMARY KEY,
    number      INTEGER NOT NULL UNIQUE,
    path        TEXT    NOT NULL UNIQUE,
    title       TEXT    NOT NULL,
    artist      TEXT    NOT NULL DEFAULT '',
    album       TEXT    NOT NULL DEFAULT '',
    duration    REAL    NOT NULL DEFAULT 0,
    search      TEXT    NOT NULL DEFAULT '',
    play_count  INTEGER NOT NULL DEFAULT 0,
    last_played REAL,
    failed_at   REAL,
    added_at    REAL    NOT NULL,
    active      INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS queue (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    song_id  INTEGER NOT NULL UNIQUE REFERENCES songs(id),
    priority INTEGER NOT NULL DEFAULT 0,
    source   TEXT    NOT NULL,
    added_at REAL    NOT NULL
);
CREATE TABLE IF NOT EXISTS history (
    id         INTEGER PRIMARY KEY,
    song_id    INTEGER NOT NULL REFERENCES songs(id),
    source     TEXT    NOT NULL,
    started_at REAL    NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

MIN_NUMBER, MAX_NUMBER = 100, 999  # cisla pisni jsou trojmistna
FAILED_PAUSE = 600  # vadny soubor se nahodne nevybere 10 minut


def normalize(text):
    """Bez diakritiky a malymi pismeny, aby hledani 'zizen' naslo 'Žízeň'."""
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


class Database:
    def __init__(self, path, cooldown=900, max_queue=50, clock=time.time):
        self.cooldown = cooldown
        self.max_queue = max_queue
        self.clock = clock
        self.playing_id = None
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.executescript(SCHEMA)
        self._renumber()

    def _renumber(self):
        """Cisla pod 100 ze starsi verze presune na volna trojmistna."""
        with self.lock, self.conn:
            used = {r["number"] for r in self._all("SELECT number FROM songs")}
            free = (n for n in range(MIN_NUMBER, MAX_NUMBER + 1) if n not in used)
            for song in self._all("SELECT id FROM songs WHERE number < ? ORDER BY number", (MIN_NUMBER,)):
                self.conn.execute("UPDATE songs SET number = ? WHERE id = ?", (next(free), song["id"]))

    def _all(self, sql, args=()):
        with self.lock:
            return [dict(row) for row in self.conn.execute(sql, args)]

    def _one(self, sql, args=()):
        rows = self._all(sql, args)
        return rows[0] if rows else None

    # --- pisne -----------------------------------------------------------

    def song(self, song_id):
        return self._one("SELECT * FROM songs WHERE id = ?", (song_id,))

    def song_by_number(self, number):
        return self._one("SELECT * FROM songs WHERE number = ? AND active = 1", (number,))

    def paths(self):
        return {r["path"]: bool(r["active"]) for r in self._all("SELECT path, active FROM songs")}

    def add_song(self, path, title, artist="", album="", duration=0, number=None):
        """Vrati id, nebo None, kdyz uz jsou vsechna cisla obsazena."""
        with self.lock, self.conn:
            used = {r["number"] for r in self._all("SELECT number FROM songs")}
            if number is None or number in used or not MIN_NUMBER <= number <= MAX_NUMBER:
                number = max(used, default=MIN_NUMBER - 1) + 1
                if number > MAX_NUMBER:
                    number = next((n for n in range(MIN_NUMBER, MAX_NUMBER + 1) if n not in used), None)
                if number is None:
                    return None
            cur = self.conn.execute(
                "INSERT INTO songs (number, path, title, artist, album, duration, search, added_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (number, path, title, artist, album, duration,
                 normalize(f"{title} {artist} {album}"), self.clock()))
            return cur.lastrowid

    def set_active(self, path, active):
        with self.lock, self.conn:
            self.conn.execute("UPDATE songs SET active = ? WHERE path = ?", (int(active), path))
            if not active:
                self.conn.execute(
                    "DELETE FROM queue WHERE song_id IN (SELECT id FROM songs WHERE path = ?)", (path,))

    def edit_song(self, song_id, number, title, artist):
        """Vrati False, kdyz uz cislo patri jine pisni."""
        with self.lock:
            song = self.song(song_id)
            try:
                with self.conn:
                    self.conn.execute(
                        "UPDATE songs SET number = ?, title = ?, artist = ?, search = ? WHERE id = ?",
                        (number, title, artist, normalize(f"{title} {artist} {song['album']}"), song_id))
            except sqlite3.IntegrityError:
                return False
            return True

    def delete_song(self, song_id):
        """Smaze pisen i s historii, jeji cislo se uvolni."""
        with self.lock, self.conn:
            for table, column in (("queue", "song_id"), ("history", "song_id"), ("songs", "id")):
                self.conn.execute(f"DELETE FROM {table} WHERE {column} = ?", (song_id,))

    def search(self, query="", limit=100, offset=0):
        where, args = ["active = 1"], []
        for word in normalize(query).split():
            like = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where.append("(search LIKE ? ESCAPE '\\' OR CAST(number AS TEXT) = ?)")
            args += [like, word]
        clause = " AND ".join(where)
        with self.lock:
            total = self._one(f"SELECT COUNT(*) AS n FROM songs WHERE {clause}", args)["n"]
            songs = self._all(
                f"SELECT * FROM songs WHERE {clause} ORDER BY number LIMIT ? OFFSET ?",
                args + [limit, offset])
            queued = {r["song_id"] for r in self._all("SELECT song_id FROM queue")}
        for song in songs:
            song["wait"] = self.remaining(song)
            song["queued"] = song["id"] in queued
        return total, songs

    def remaining(self, song):
        """Kolik sekund zbyva, nez pujde pisen znovu vybrat."""
        now = self.clock()
        last = song["last_played"]
        if last is None or last > now:  # budouci cas = nekdo posunul hodiny
            return 0
        return max(0, int(last + self.cooldown - now + 0.999))

    # --- fronta ----------------------------------------------------------

    def enqueue(self, song_id, source, priority=False):
        """Vrati (vysledek, pisen, zbyvajici sekundy)."""
        with self.lock, self.conn:
            song = self.song(song_id)
            if not song or not song["active"]:
                return "unknown", None, 0
            if song["id"] == self.playing_id:
                return "playing", song, self.remaining(song)
            row = self._one("SELECT * FROM queue WHERE song_id = ?", (song_id,))
            if row:
                if priority and not row["priority"]:
                    self.conn.execute("DELETE FROM queue WHERE id = ?", (row["id"],))
                else:
                    return "queued", song, 0
            else:
                wait = self.remaining(song)
                if wait:
                    return "cooldown", song, wait
                if not priority and self.queue_length() >= self.max_queue:
                    return "full", song, 0
            self.conn.execute(
                "INSERT INTO queue (song_id, priority, source, added_at) VALUES (?,?,?,?)",
                (song_id, int(priority), source, self.clock()))
            return "ok", song, 0

    def queue_length(self):
        return self._one("SELECT COUNT(*) AS n FROM queue")["n"]

    def queue(self):
        return self._all(
            "SELECT q.id, q.song_id, q.priority, q.source, s.number, s.title, s.artist, s.duration"
            " FROM queue q JOIN songs s ON s.id = q.song_id ORDER BY q.priority DESC, q.id")

    def remove_from_queue(self, queue_id):
        with self.lock, self.conn:
            return self.conn.execute("DELETE FROM queue WHERE id = ?", (queue_id,)).rowcount > 0

    # --- prehravani ------------------------------------------------------

    def take_next(self, autoplay=True):
        """Vybere dalsi pisen a rovnou ji zapocita. None = neni co hrat."""
        with self.lock, self.conn:
            first = self._one("SELECT * FROM queue ORDER BY priority DESC, id LIMIT 1")
            if first:
                self.conn.execute("DELETE FROM queue WHERE id = ?", (first["id"],))
                song, source = self.song(first["song_id"]), first["source"]
            elif autoplay:
                song, source = self._random_song(), "auto"
            else:
                song = None
            if not song:
                self.playing_id = None
                return None
            now = self.clock()
            self.conn.execute(
                "UPDATE songs SET play_count = play_count + 1, last_played = ? WHERE id = ?",
                (now, song["id"]))
            cur = self.conn.execute(
                "INSERT INTO history (song_id, source, started_at) VALUES (?,?,?)",
                (song["id"], source, now))
            self.playing_id = song["id"]
            return {"song": song, "source": source, "history_id": cur.lastrowid}

    def _random_song(self):
        now = self.clock()
        usable = "active = 1 AND (failed_at IS NULL OR failed_at < ?)"
        song = self._one(
            f"SELECT * FROM songs WHERE {usable} AND (last_played IS NULL OR last_played <= ?"
            " OR last_played > ?) ORDER BY play_count, RANDOM() LIMIT 1",
            (now - FAILED_PAUSE, now - self.cooldown, now))
        # Malo pisni: vsechny nedavno hraly, tak aspon tu, co hrala nejdavneji.
        return song or self._one(
            f"SELECT * FROM songs WHERE {usable} ORDER BY last_played LIMIT 1", (now - FAILED_PAUSE,))

    def playback_ended(self, play, failed=False):
        """Nepovedene prehrani se nepocita."""
        with self.lock, self.conn:
            self.playing_id = None
            song = play["song"]
            if failed:
                self.conn.execute(
                    "UPDATE songs SET play_count = ?, last_played = ?, failed_at = ? WHERE id = ?",
                    (song["play_count"], song["last_played"], self.clock(), song["id"]))
                self.conn.execute("DELETE FROM history WHERE id = ?", (play["history_id"],))
            else:
                self.conn.execute("UPDATE songs SET failed_at = NULL WHERE id = ?", (song["id"],))

    # --- ostatni ---------------------------------------------------------

    def get_setting(self, key, default):
        row = self._one("SELECT value FROM settings WHERE key = ?", (key,))
        return row["value"] if row else default

    def set_setting(self, key, value):
        with self.lock, self.conn:
            self.conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?,?)", (key, str(value)))

    def backup(self, target):
        copy = sqlite3.connect(str(target))
        try:
            with self.lock:
                self.conn.backup(copy)
        finally:
            copy.close()
