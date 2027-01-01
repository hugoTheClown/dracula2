import io
import os
import pty
import tempfile
import threading
import time
import unittest
import wave
from http.server import BaseHTTPRequestHandler, HTTPServer

from werkzeug.security import generate_password_hash

from jukebox import keypad
from jukebox.config import Config, write_private
from jukebox.db import Database
from jukebox.library import Library
from jukebox.player import Player, mpv_volume
from jukebox.speaker import Speaker
from jukebox.web import create_app, safe_name


class Clock:
    now = 1_000_000.0

    def __call__(self):
        return self.now


def wav(seconds=1):
    data = io.BytesIO()
    with wave.open(data, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(8000)
        out.writeframes(b"\0\0" * int(8000 * seconds))
    return data.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config = Config(self.tmp.name)
        self.clock = Clock()
        self.db = Database(self.config.db, 900, 3, self.clock)
        self.addCleanup(self.db.conn.close)

    def songs(self, count):
        return [self.db.add_song(f"{i}.mp3", f"Píseň {i}", "Žlutý pes") for i in range(1, count + 1)]


class QueueTest(Base):
    def put(self, song, **kw):
        return self.db.enqueue(song, "web", **kw)[0]

    def take(self):
        play = self.db.take_next()
        self.db.playback_ended(play)
        return play["song"]["id"]

    def test_order_and_priority(self):
        a, b, c, d = self.songs(4)
        for song in (a, b, c):
            self.assertEqual(self.put(song), "ok")
        self.assertEqual(self.put(d), "full")
        self.assertEqual(self.put(d, priority=True), "ok")
        self.assertEqual(self.put(c, priority=True), "ok")  # presun z fronty
        self.assertEqual([self.take() for _ in range(4)], [d, c, a, b])

    def test_duplicate_playing_and_cooldown(self):
        a, _ = self.songs(2)
        self.put(a)
        self.assertEqual(self.put(a), "queued")
        play = self.db.take_next()
        self.assertEqual(self.put(a), "playing")
        self.db.playback_ended(play)
        self.clock.now += 899
        self.assertEqual(self.db.enqueue(a, "web")[::2], ("cooldown", 1))
        self.assertEqual(self.put(a, priority=True), "cooldown")
        self.clock.now += 1
        self.assertEqual(self.put(a), "ok")
        self.assertEqual(self.put(999), "unknown")

    def test_random_takes_least_played(self):
        ids = self.songs(5)
        self.assertEqual({self.take() for _ in range(5)}, set(ids))
        self.assertEqual({s["play_count"] for s in self.db.search()[1]}, {1})
        # vse v cooldownu: hraje nejdavnejsi, ne ticho
        self.clock.now += 10
        self.assertIn(self.take(), ids)

    def test_failed_playback_is_not_counted(self):
        a, b = self.songs(2)
        self.put(a)
        self.db.playback_ended(self.db.take_next(), failed=True)
        self.assertEqual((self.db.song(a)["play_count"], self.db.song(a)["last_played"]), (0, None))
        self.assertEqual(self.take(), b)
        self.assertEqual(self.db._all("SELECT song_id FROM history"), [{"song_id": b}])

    def test_empty(self):
        self.assertIsNone(self.db.take_next())
        self.songs(1)
        self.assertIsNone(self.db.take_next(autoplay=False))

    def test_search(self):
        self.songs(3)
        self.assertEqual(self.db.search("zluty PISEN 2")[0], 1)
        self.assertEqual(self.db.search("%")[0], 0)
        self.assertEqual(self.db.search("101")[1][0]["title"], "Píseň 2")

    def test_numbers_have_three_digits(self):
        first = self.db.add_song("x.mp3", "X", number=999)
        self.assertEqual(self.db.song(first)["number"], 999)
        self.assertEqual(self.db.song(self.db.add_song("y.mp3", "Y"))["number"], 100)
        for i in range(898):
            self.db.add_song(f"{i}.mp3", "Z")
        self.assertIsNone(self.db.add_song("moc.mp3", "Moc"))

    def test_old_numbers_move_above_hundred(self):
        a, b, c = self.songs(3)
        self.db.conn.executescript(f"UPDATE songs SET number = number - 99 WHERE id != {c}")
        self.db._renumber()
        self.assertEqual([self.db.song(s)["number"] for s in (a, b, c)], [100, 101, 102])


class LibraryTest(Base):
    def test_scan_remove_return_and_backup(self):
        lib = Library(self.db, self.config.music, self.config.backup)
        (self.config.music / "142.wav").write_bytes(wav())
        (self.config.music / "Kapela - Song.wav").write_bytes(wav())
        (self.config.music / "rozbita.mp3").write_bytes(b"nic")
        (self.config.music / "text.txt").write_text("x")
        lib.scan()
        self.assertEqual(self.db.search()[0], 0)  # jeste se muzou kopirovat
        lib.scan(min_age=0)
        self.assertEqual(self.db.search()[0], 3)
        self.assertAlmostEqual(self.db.song_by_number(142)["duration"], 1)
        song = self.db.search("kapela")[1][0]
        self.assertEqual((song["artist"], song["title"]), ("Kapela", "Song"))
        self.db.enqueue(song["id"], "web")
        path = self.config.music / song["path"]
        path.rename(path.with_suffix(".bak"))
        lib.scan(min_age=0)
        self.assertEqual((self.db.search()[0], self.db.queue()), (2, []))
        path.with_suffix(".bak").rename(path)
        lib.scan(min_age=0)
        self.assertEqual(self.db.search("kapela")[1][0]["number"], song["number"])
        lib.daily_backup()
        self.assertEqual(len(list(self.config.backup.glob("*.db"))), 1)


class KeypadTest(Base):
    def test_over_serial_line(self):
        self.songs(2)
        master, slave = pty.openpty()
        stop = threading.Event()
        thread = threading.Thread(target=keypad.run, args=(self.db, os.ttyname(slave), 9600, stop))
        thread.start()
        try:
            time.sleep(0.5)
            os.write(master, b"10")
            time.sleep(0.1)
            os.write(master, b"1\r\nSONG:101\r\n777\nSONG:\nAT\n")
            answer = b""
            while answer.count(b"\n") < 3:
                answer += os.read(master, 100)
            self.assertEqual(answer.replace(b"\r", b""), b"OK 101\nQUEUED 101\nNONE\n")
            os.write(master, b"100")  # bez konce radku
            self.assertEqual(os.read(master, 100).strip(), b"OK 100")
        finally:
            stop.set()
            thread.join(5)
            os.close(master)
            os.close(slave)
        self.assertEqual([q["number"] for q in self.db.queue()], [101, 100])


class SpeakerTest(unittest.TestCase):
    def start(self, mode, works=True):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                fake.commands.append(self.path.split("command=")[1])
                if "reboot" in self.path:
                    answer = "OK"
                elif "switchmode" in self.path:
                    fake.mode, answer = "40", "OK"
                elif fake.works:
                    answer = '{"mode":"%s","vol":"69"}' % fake.mode
                else:
                    answer = "unknown command"
                self.send_response(200)
                self.end_headers()
                self.wfile.write(answer.encode())

            def log_message(self, *args):
                pass

        self.commands, self.mode, self.works = [], mode, works
        server = HTTPServer(("127.0.0.1", self.port), Handler)
        self.port = server.server_port
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()

        def shutdown():
            server.shutdown()
            server.server_close()
            thread.join()
        return shutdown

    def watch(self):
        stop = threading.Event()
        self.speaker = Speaker("127.0.0.1", self.port, 0.2, 0.05, 0.01)
        thread = threading.Thread(target=self.speaker.run, args=(stop,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(stop.set)

    def switches(self):
        return sum("switchmode" in c for c in self.commands)

    def test_switch_after_every_power_on(self):
        self.port = 0
        shutdown = self.start("0")
        self.watch()
        time.sleep(0.1)
        self.assertEqual(self.speaker.status, "starting")
        self.assertEqual(self.commands, [])  # pri startu se jich na nic nepta
        time.sleep(0.6)
        self.assertEqual((self.mode, self.switches()), ("40", 1))
        self.mode = "0"  # bez vypnuti uz do nich nesaha
        time.sleep(0.3)
        self.assertEqual(self.switches(), 1)
        self.assertEqual(self.speaker.status, "ready")
        shutdown()
        time.sleep(0.3)
        self.assertEqual(self.speaker.status, "offline")
        shutdown = self.start("0")
        time.sleep(0.7)
        shutdown()
        self.assertEqual((self.mode, self.switches()), ("40", 1))

    def test_other_source_and_stuck_speaker(self):
        self.port = 0
        shutdown = self.start("41", works=False)
        self.addCleanup(shutdown)
        self.watch()
        time.sleep(1.5)
        self.assertEqual(self.switches(), 0)
        self.assertEqual(self.speaker.status, "stuck")
        self.assertEqual(self.commands.count("reboot"), 1)  # restart jen jednou
        self.works = True  # probralo se a hraje z Bluetooth
        time.sleep(0.4)
        self.assertEqual((self.mode, self.switches()), ("41", 0))
        self.assertEqual(self.speaker.status, "other")


class WebTest(Base):
    def setUp(self):
        super().setUp()
        write_private(self.config.password_file, generate_password_hash("tajneheslo"))
        self.player = Player(self.db, self.config.music)
        self.lib = Library(self.db, self.config.music, self.config.backup)
        self.client = create_app(self.config, self.db, self.player, self.lib).test_client()

    def post(self, url, method="POST", **data):
        return self.client.open(url, method=method, json=data, headers={"X-Jukebox": "1"})

    def login(self):
        self.assertEqual(self.post("/api/login", password="tajneheslo").status_code, 200)

    def test_guest(self):
        a, b = self.songs(2)
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/api/state").json["speaker"], "off")
        self.assertEqual(self.client.post("/api/queue", json={"song_id": a}).status_code, 400)
        self.assertEqual(self.post("/api/queue", song_id=a).status_code, 200)
        self.assertEqual(self.post("/api/queue", song_id=a).status_code, 409)
        self.assertEqual(self.post("/api/queue", song_id="x").status_code, 400)
        self.assertEqual(self.post("/api/queue", song_id=b, priority=True).status_code, 403)
        for url, method in (("/api/queue/1", "DELETE"), ("/api/skip", "POST"), ("/api/pause", "POST"),
                            ("/api/volume", "POST"), ("/api/upload", "POST"), (f"/api/songs/{a}", "PATCH"),
                            (f"/api/songs/{a}", "DELETE")):
            self.assertEqual(self.post(url, method).status_code, 403, url)
        self.assertNotIn("path", self.client.get("/api/songs").json["songs"][0])

    def test_admin(self):
        a, b = self.songs(2)
        self.login()
        self.post("/api/queue", song_id=a)
        self.assertEqual(self.post("/api/queue", song_id=b, priority=True).status_code, 200)
        queue = self.client.get("/api/state").json["queue"]
        self.assertEqual([q["song_id"] for q in queue], [b, a])
        self.assertEqual(self.post(f"/api/queue/{queue[0]['id']}", "DELETE").status_code, 200)
        self.assertEqual(self.post(f"/api/songs/{a}", "PATCH", number=101, title="X").status_code, 409)
        self.assertEqual(self.post(f"/api/songs/{a}", "PATCH", number=107, title="X", artist="Y").status_code, 200)
        self.assertEqual(self.db.song_by_number(107)["title"], "X")
        self.assertEqual(self.post("/api/volume", volume=101).status_code, 400)
        write_private(self.config.password_file, generate_password_hash("jineheslo"))
        self.assertFalse(self.client.get("/api/state").json["admin"])

    def test_upload(self):
        self.login()
        send = lambda name: self.client.post("/api/upload", headers={"X-Jukebox": "1"},
                                             data={"file": (io.BytesIO(wav()), name)})
        self.assertEqual(send("../../Žába.wav").json["title"], "Žába")
        self.assertEqual(send("Žába.wav").status_code, 409)
        self.assertEqual(send("x.sh").status_code, 400)
        self.assertEqual([p.name for p in (self.config.music / "nahrane").iterdir()], ["Žába.wav"])

    def test_delete(self):
        for folder in ("", "jina"):
            (self.config.music / folder).mkdir(exist_ok=True)
            (self.config.music / folder / "x.wav").write_bytes(wav())
        self.lib.scan(min_age=0)
        a, b = (s["id"] for s in self.db.search()[1])
        self.login()
        self.post("/api/queue", song_id=a)
        play = self.db.take_next()
        self.assertEqual(self.post(f"/api/songs/{a}", "DELETE").status_code, 409)  # hraje
        self.db.playback_ended(play)
        self.post("/api/queue", song_id=b)
        for song in (a, b):
            self.assertEqual(self.post(f"/api/songs/{song}", "DELETE").status_code, 200)
        self.assertEqual(self.post(f"/api/songs/{a}", "DELETE").status_code, 404)
        self.lib.scan(min_age=0)
        self.assertEqual((self.db.search()[0], self.db.queue()), (0, []))
        self.assertEqual(sorted(p.name for p in self.config.trash.iterdir()), ["x (2).wav", "x.wav"])

    def test_login_lock(self):
        codes = [self.post("/api/login", password="x").status_code for _ in range(6)]
        self.assertEqual(codes, [403] * 5 + [429])

    def test_safe_name(self):
        self.assertEqual(safe_name("..\\a/../b?.MP3"), "b.mp3")
        self.assertEqual(safe_name(".mp3"), "")


class PlayerTest(Base):
    """Opravdove mpv, jen bez zvuku."""

    def setUp(self):
        super().setUp()
        command = (os.environ.get("MPV", "mpv"), "--ao=null")
        self.player = Player(self.db, self.config.music, autoplay=False, command=command)

    def add(self, name, seconds):
        (self.config.music / name).write_bytes(wav(seconds) if seconds else b"rozbite")
        return self.db.add_song(name, name, duration=seconds)

    def wait(self, condition, limit=10):
        end = time.monotonic() + limit
        while not condition():
            self.assertLess(time.monotonic(), end, "nestihlo se")
            time.sleep(0.02)

    def test_volume_is_linear(self):
        self.assertEqual((mpv_volume(0), mpv_volume(100)), (0, 100))
        self.assertAlmostEqual((mpv_volume(30) / 100) ** 3, 0.3, 3)  # mpv umocnuje na treti

    def test_play_pause_skip_and_broken_file(self):
        short, long, broken = self.add("a.wav", 1), self.add("b.wav", 60), self.add("c.wav", 0)
        for song in (broken, short, long):
            self.db.enqueue(song, "web")
        thread = threading.Thread(target=self.player.run)
        thread.start()
        try:
            self.wait(lambda: (self.player.state() or {}).get("id") == long)
            self.assertEqual([self.db.song(s)["play_count"] for s in (short, long, broken)], [1, 1, 0])
            self.player.set_volume(30)
            self.player.set_paused(True)
            elapsed = self.player.state()["elapsed"]
            time.sleep(0.3)
            self.assertEqual(self.player.state()["elapsed"], elapsed)
            self.player.set_paused(False)
            self.assertTrue(self.player.skip())
            self.wait(lambda: self.player.state() is None)
            self.assertIsNone(self.db.song(long)["failed_at"])
        finally:
            self.player.stop()
            thread.join(5)
        self.assertFalse(thread.is_alive())


if __name__ == "__main__":
    unittest.main()
