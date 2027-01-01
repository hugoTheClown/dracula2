"""Hlida wifi reproduktory (modul Linkplay), ktere si po zapnuti nepamatuji linkovy vstup.

Hudba do nich jde kabelem, pres sit se jen prepne vstup. Prepina se pouze rezim 0
(zadny zdroj), takze kdo si na nich pusti Bluetooth nebo wifi, toho hlidac nerusi.
"""
import http.client
import json
import logging
import socket

log = logging.getLogger(__name__)
NO_SOURCE, LINE_IN = "0", "40"
# Reproduktory se pri startu umi zaseknout, proto je chvili nechame uplne byt.
SETTLE, CHECK = 120, 10


def reachable(host, port):
    try:
        with socket.create_connection((host, port), timeout=3):
            return True
    except OSError:
        return False


def command(host, port, text):
    conn = http.client.HTTPConnection(host, port, timeout=10)
    try:
        conn.request("GET", f"/httpapi.asp?command={text}")
        return conn.getresponse().read(10000).decode("utf-8", "replace")
    finally:
        conn.close()


def mode(host, port):
    """Cislo vstupu, nebo None, kdyz prehravaci cast neodpovida."""
    try:
        status = json.loads(command(host, port, "getPlayerStatus"))
        return str(status["mode"])
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
        return None


def select_line_in(host, port, stop, pause=4):
    """Vrati True, kdyz uz neni co resit."""
    current = mode(host, port)
    if current != NO_SOURCE:
        return current is not None
    try:
        command(host, port, "setPlayerCmd:switchmode:line-in")
    except (OSError, http.client.HTTPException):
        return False
    stop.wait(pause)
    if mode(host, port) != LINE_IN:
        return False
    log.info("Reproduktory prepnute na linkovy vstup")
    return True


def run(host, stop, port=80, settle=SETTLE, check=CHECK, pause=4):
    if not host:
        return
    done = warned = False
    online = None
    while not stop.is_set():
        now = reachable(host, port)
        if now != online:
            log.info("Reproduktory %s", "jsou v siti" if now else "nejsou v siti")
            online, done, warned = now, False, False
            if now:
                stop.wait(settle)
                continue
        if online and not done:
            done = select_line_in(host, port, stop, pause)
            if not done and not warned:
                log.warning("Reproduktory nejdou prepnout na linku, zkousim to dal. "
                            "Kdyz to nepomuze, vypni je na 30 sekund ze zasuvky.")
                warned = True
        stop.wait(check)
