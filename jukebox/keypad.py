"""Cte cisla pisni z Arduina pres USB.

Arduino posle radek "SONG:125" (puvodni program) nebo jen "125", jukebox odpovi jednim radkem:
  OK 125      zarazeno do fronty
  QUEUED 125  uz ve fronte ceka
  PLAYING 125 prave hraje
  WAIT 540    hrala nedavno, znovu pujde za 540 sekund
  FULL        fronta je plna
  NONE        takove cislo neni
"""
import logging

import serial
from serial.tools import list_ports

log = logging.getLogger(__name__)
# Arduino, Arduino.org, CH340, FTDI, CP210x
VENDORS = {0x2341, 0x2A03, 0x1A86, 0x0403, 0x10C4}


def find_port():
    for port in list_ports.comports():
        if port.vid in VENDORS:
            return port.device
    return None


def handle_line(db, line):
    """Zpracuje jeden radek, vrati odpoved nebo None (radek neni cislo)."""
    text = line.decode("ascii", "ignore").strip().removeprefix("SONG:").strip()
    if not (text.isdigit() and len(text) <= 3):
        if line.strip():
            log.warning("Klavesnice poslala neco jineho nez cislo: %r", line)
        return None
    song = db.song_by_number(int(text))
    result, _, wait = db.enqueue(song["id"], "keypad") if song else ("unknown", None, 0)
    log.info("Klavesnice: %s -> %s", text, result)
    return {"ok": f"OK {int(text)}", "queued": f"QUEUED {int(text)}", "playing": f"PLAYING {int(text)}",
            "cooldown": f"WAIT {wait}", "full": "FULL", "unknown": "NONE"}[result]


def run(db, port, baud, stop, on_change=lambda: None):
    if port.lower() == "off":
        return
    last_error = None
    while not stop.is_set():
        device = find_port() if port.lower() == "auto" else port
        if device:
            try:
                with serial.Serial(device, baud, timeout=1, write_timeout=1) as conn:
                    log.info("Klavesnice pripojena na %s", device)
                    last_error, buffer = None, b""
                    while not stop.is_set():
                        data = conn.read(conn.in_waiting or 1)
                        buffer += data.replace(b"\r", b"\n")
                        if not data and buffer:  # cislo bez konce radku, sekunda ticha
                            buffer += b"\n"
                        *lines, buffer = buffer.split(b"\n")
                        buffer = buffer[-64:]
                        for line in lines:
                            answer = handle_line(db, line)
                            if answer:
                                on_change()
                                conn.write(answer.encode() + b"\n")
            except (OSError, serial.SerialException) as error:
                if str(error) != last_error:
                    log.warning("Klavesnice %s: %s", device, error)
                    last_error = str(error)
        stop.wait(3)
