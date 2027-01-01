"""Webove rozhrani a API."""
import functools
import os
import re
import tempfile
import time
import unicodedata
from datetime import timedelta
from pathlib import Path

from flask import Flask, abort, jsonify, render_template, request, session
from werkzeug.security import check_password_hash

from .db import MAX_NUMBER, MIN_NUMBER
from .library import EXTENSIONS

MAX_FAILURES, LOCK_SECONDS = 5, 60


def create_app(config, db, player, library, speaker=None):
    app = Flask(__name__)
    app.secret_key = config.secret_key()
    app.config.update(
        MAX_CONTENT_LENGTH=config.max_upload,
        SESSION_COOKIE_SAMESITE="Strict",
        SESSION_COOKIE_HTTPONLY=True,
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    )
    failures = {}

    def password_hash():
        try:
            return config.password_file.read_text().strip()
        except FileNotFoundError:
            return ""

    def is_admin():
        # Zmena hesla odhlasi vsechny, protoze se zmeni i otisk.
        current = password_hash()
        return bool(current) and session.get("admin") == current[-16:]

    def admin_only(view):
        @functools.wraps(view)
        def wrapper(*args, **kwargs):
            if not is_admin():
                abort(403, "Nejdřív se přihlas.")
            return view(*args, **kwargs)
        return wrapper

    def body():
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}

    def integer(data, key, low, high):
        value = data.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            abort(400, f"Neplatná hodnota: {key}")
        return value

    @app.before_request
    def same_origin_only():
        # Cizi stranka tuhle hlavicku poslat nemuze, takze nemuze ovladat jukebox.
        if request.method not in ("GET", "HEAD") and request.headers.get("X-Jukebox") != "1":
            abort(400, "Chybí hlavička X-Jukebox.")

    @app.after_request
    def headers(response):
        response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
        response.headers["X-Content-Type-Options"] = "nosniff"
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def error(err):
        text = "Soubor je moc velký." if err.code == 413 else err.description
        return jsonify(error=text), err.code

    for code in (400, 403, 404, 405, 409, 413, 429):
        app.register_error_handler(code, error)

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/api/state")
    def state():
        return jsonify(now=player.state(), queue=db.queue(), paused=player.paused,
                       volume=player.volume, admin=is_admin(),
                       speaker=speaker.status if speaker else "off")

    @app.get("/api/songs")
    def songs():
        offset = max(0, request.args.get("offset", 0, int))
        total, found = db.search(request.args.get("q", "")[:100], 100, min(offset, 10**9))
        keys = ("id", "number", "title", "artist", "duration", "play_count", "wait", "queued")
        return jsonify(total=total, songs=[{k: s[k] for k in keys} for s in found])

    @app.post("/api/queue")
    def enqueue():
        data = body()
        priority = data.get("priority") is True
        if priority and not is_admin():
            abort(403, "Prioritu může dát jen správce.")
        result, _, wait = db.enqueue(integer(data, "song_id", 1, 2**62), "web", priority)
        if result != "ok":
            message = {
                "unknown": "Taková píseň tu není.",
                "playing": "Ta právě hraje.",
                "queued": "Ta už ve frontě čeká.",
                "cooldown": f"Hrála nedávno, znovu půjde za {wait // 60}:{wait % 60:02d}.",
                "full": "Fronta je plná, zkus to za chvíli.",
            }[result]
            return jsonify(error=message, result=result, wait=wait), 404 if result == "unknown" else 409
        player.wake.set()
        return jsonify(result="ok")

    @app.delete("/api/queue/<int:queue_id>")
    @admin_only
    def dequeue(queue_id):
        if not db.remove_from_queue(queue_id):
            abort(404, "Ve frontě už není.")
        return jsonify(result="ok")

    @app.post("/api/skip")
    @admin_only
    def skip():
        return jsonify(result="ok" if player.skip() else "idle")

    @app.post("/api/pause")
    @admin_only
    def pause():
        player.set_paused(body().get("paused") is True)
        return jsonify(result="ok")

    @app.post("/api/volume")
    @admin_only
    def volume():
        player.set_volume(integer(body(), "volume", 0, 100))
        return jsonify(result="ok")

    @app.patch("/api/songs/<int:song_id>")
    @admin_only
    def edit(song_id):
        data = body()
        title, artist = (str(data.get(k, "")).strip()[:200] for k in ("title", "artist"))
        number = integer(data, "number", MIN_NUMBER, MAX_NUMBER)
        if not title:
            abort(400, "Název nesmí být prázdný.")
        if not db.song(song_id):
            abort(404, "Taková píseň tu není.")
        if not db.edit_song(song_id, number, title, artist):
            abort(409, "Tohle číslo už má jiná píseň.")
        return jsonify(result="ok")

    @app.delete("/api/songs/<int:song_id>")
    @admin_only
    def delete(song_id):
        try:
            result = library.delete(song_id, config.trash)
        except OSError:
            app.logger.exception("Pisen nejde smazat")
            abort(409, "Soubor se nepodařilo smazat.")
        if result == "playing":
            abort(409, "Právě hraje, nejdřív ji přeskoč.")
        if result == "unknown":
            abort(404, "Taková píseň tu není.")
        return jsonify(result="ok")

    @app.post("/api/upload")
    @admin_only
    def upload():
        file = request.files.get("file")
        name = safe_name(file.filename if file else "")
        if not name:
            abort(400, "Podporované formáty: " + ", ".join(sorted(e[1:] for e in EXTENSIONS)))
        folder = Path(config.music, "nahrane")
        folder.mkdir(exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=".", suffix=".part", dir=folder)
        os.close(fd)
        try:
            file.save(temporary)
            os.chmod(temporary, 0o644)
            target = folder / name
            try:
                os.link(temporary, target)  # na rozdil od rename nic neprepise
            except FileExistsError:
                abort(409, "Soubor s tímhle názvem už tu je.")
        finally:
            os.unlink(temporary)
        song = db.song(library.add_file(target))
        if not song:
            target.unlink()
            abort(409, "Všechna čísla písní jsou obsazená.")
        player.wake.set()
        return jsonify(result="ok", number=song["number"], title=song["title"])

    @app.post("/api/login")
    def login():
        stored = password_hash()
        if not stored:
            abort(403, "Heslo správce ještě není nastavené, viz README.")
        address, now = request.remote_addr, time.monotonic()
        count, since = failures.get(address, (0, now))
        if now - since > LOCK_SECONDS:
            count = 0
        if count >= MAX_FAILURES:
            abort(429, "Moc pokusů, zkus to za minutu.")
        if not check_password_hash(stored, str(body().get("password", ""))[:200]):
            failures[address] = (count + 1, now)
            abort(403, "Špatné heslo.")
        failures.pop(address, None)
        session.permanent = True
        session["admin"] = stored[-16:]
        return jsonify(result="ok")

    @app.post("/api/logout")
    def logout():
        session.clear()
        return jsonify(result="ok")

    return app


def safe_name(filename):
    """Jmeno bez cesty a divnych znaku, diakritika zustane. '' = nepodporovano."""
    name = unicodedata.normalize("NFC", filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    path = Path(re.sub(r'[\x00-\x1f<>:"|?*\ud800-\udfff]', "", name).strip(" ."))
    if path.suffix.lower() not in EXTENSIONS or not path.stem:
        return ""
    stem = path.stem.encode("utf-8")[:180].decode("utf-8", "ignore").strip()
    return stem + path.suffix.lower()
