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
SETTLE, CHECK = 60, 10
PATIENCE = 4  # tolik neuspechu po sobe, nez je zkusime restartovat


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


class Speaker:
    """Stav pro web:
    off        nenastaveno
    offline    vypnute nebo mimo sit
    starting   pripojily se, nechavame je nabehnout
    switching  prepinaji se na linku
    ready      hraji z linky
    other      nekdo na nich vybral jiny vstup
    stuck      nabehly jen napul, prehravaci cast neodpovida
    restarting zasekly se, restartujeme je
    """

    def __init__(self, host, port=80, settle=SETTLE, check=CHECK, pause=4):
        self.host, self.port = host, port
        self.settle, self.check, self.pause = settle, check, pause
        self.status = "starting" if host else "off"
        self.failures = 0
        self.restarted = False  # jen jednou, dokud se zase nerozjedou

    def send(self, text):
        try:
            return command(self.host, self.port, text).strip()[:80]
        except (OSError, http.client.HTTPException) as error:
            return f"chyba: {error}"

    def prepare(self, stop):
        """Prepne na linku, kdyz neni vybrany zadny zdroj."""
        current = mode(self.host, self.port)
        if current == NO_SOURCE:
            self.status = "switching"
            self.send("setPlayerCmd:switchmode:line-in")
            stop.wait(self.pause)
            current = mode(self.host, self.port)
            if current == LINE_IN:
                log.info("Reproduktory prepnute na linkovy vstup")
        if current not in (None, NO_SOURCE):
            self.status = "ready" if current == LINE_IN else "other"
            self.failures, self.restarted = 0, False
            return
        self.failures += 1
        if self.failures == 1:
            log.warning("Reproduktory nejdou prepnout na linku, zkousim to dal")
        if self.failures >= PATIENCE and not self.restarted:
            self.restarted, self.status = True, "restarting"
            log.warning("Reproduktory se zasekly, restartuji je: %s", self.send("reboot"))
        elif self.status != "restarting" or self.failures >= 3 * PATIENCE:
            self.status = "stuck"

    def run(self, stop):
        if not self.host:
            return
        online = None
        while not stop.is_set():
            now = reachable(self.host, self.port)
            if now != online:
                log.info("Reproduktory %s", "jsou v siti" if now else "nejsou v siti")
                online, self.failures = now, 0
                self.status = "starting" if now else "offline"
                if now:
                    stop.wait(self.settle)
                    continue
            if online and self.status not in ("ready", "other"):
                self.prepare(stop)
            stop.wait(self.check)
