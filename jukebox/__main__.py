"""python3 -m jukebox            spusti jukebox
python3 -m jukebox password   nastavi heslo spravce"""
import getpass
import logging
import signal
import sys
import threading

from werkzeug.security import generate_password_hash

from .config import Config, write_private


def set_password(config):
    first = getpass.getpass("Nove heslo spravce: ")
    if len(first) < 6:
        sys.exit("Heslo musi mit aspon 6 znaku.")
    if first != getpass.getpass("Jeste jednou: "):
        sys.exit("Hesla se neshoduji.")
    write_private(config.password_file, generate_password_hash(first))
    print("Heslo je nastavene.")


def serve(config):
    from waitress import create_server

    from . import keypad
    from .db import Database
    from .library import Library
    from .player import Player
    from .speaker import Speaker
    from .web import create_app

    db = Database(config.db, config.cooldown, config.max_queue)
    player = Player(db, config.music, config.autoplay)
    library = Library(db, config.music, config.backup)
    speaker = Speaker(config.speaker)
    stop = threading.Event()
    app = create_app(config, db, player, library, speaker)
    server = create_server(
        app, host=config.host, port=config.port, threads=8,
        max_request_body_size=config.max_upload + 1024 * 1024,
        trusted_proxy="127.0.0.1", trusted_proxy_headers="x-forwarded-for",
        clear_untrusted_proxy_headers=True)

    def shutdown(*_):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, shutdown)
    threads = [
        threading.Thread(target=library.run, args=(stop,), daemon=True),
        threading.Thread(target=player.run),
        threading.Thread(target=keypad.run, daemon=True,
                         args=(db, config.serial_port, config.serial_baud, stop, player.wake.set)),
        threading.Thread(target=speaker.run, args=(stop,), daemon=True),
    ]
    for thread in threads:
        thread.start()
    logging.info("Jukebox bezi na http://%s:%s", config.host, config.port)
    try:
        server.run()
    finally:
        stop.set()
        player.stop()
        threads[1].join(5)


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    config = Config()
    if sys.argv[1:] == ["password"]:
        set_password(config)
    elif not sys.argv[1:]:
        serve(config)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
