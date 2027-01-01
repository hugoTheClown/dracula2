# Dracula jukebox

Jukebox pro Intel NUC s Debianem 12. Pravidla fronty, instalace, zapojení a řešení potíží jsou v `README.md`.
S uživatelem mluv česky a neformálně. Web i dokumentace jsou česky.

## Zásady

- Hotový jukebox běží **bez monitoru** mezi lidmi. Přednost má spolehlivost a bezpečnost před novými funkcemi.
- Repo je **veřejné**. Nepatří do něj hudba, databáze, hesla, IP adresy ani osobní údaje.
- Používej jen balíčky z Debianu, žádný pip ani npm. RAM je málo (4 GB).
- `ssh` a `apache2` musí zůstat zapnuté.
- `sudo` chce heslo, takové příkazy předej uživateli.
- Hotové změny commitni a pushni do `main`. Předchozí verze se jednou ztratila.

## Pravidla, která uživatel určil

- Fronta hraje v pořadí zadání, prioritní písně od správce jdou před ostatní.
- Píseň v cooldownu (15 minut) nejde zadat, ani přednostně.
- Z prázdné fronty hraje náhodná píseň s nejmenším počtem přehrání.
- Čísla písní jsou 100 až 999.

## Provoz

- Služba je uživatelská: `systemctl --user restart jukebox`, log `journalctl --user -u jukebox`.
  Restart přeruší hudbu, tak ho dělej jen po změně kódu a když prošly testy.
- `install.sh` kopíruje `deploy/jukebox.service` do `~/.config/systemd/user/` a doplní `@REPO@`.
  Po úpravě šablony ji nasaď znovu a spusť `systemctl --user daemon-reload`.
- Služba vidí domovskou složku jen pro čtení, zapisovat smí do `~/jukebox`.
  V uživatelské službě to funguje jen s `PrivateUsers=yes`.
- Sériový port drží jukebox, před `avrdude` ho zastav. Otevření portu Arduino restartuje,
  hlášky `............` a `DRACULA NUMERIC KEYPAD` v logu jsou proto v pořádku.

## Testy

`python3 -m unittest` potřebuje nainstalované `mpv` (hraje bez zvuku) a trvá asi 10 sekund.
Arduino se v testech simuluje přes pty.

## Arduino

- V Nanu je v.2 z `arduino/jukebox_keypad`. Před nahráním nové verze musí jít vrátit `arduino/original/flash.hex`.
- Tlačítka jsou průmyslová na odporovém žebříku (asi 1k) na pinu A0. Uživatel ho zatím chce nechat.
  Kdyby zlobil, dohodnutá náhrada je vlastní pin pro každé tlačítko: 1–8 na D2–D9, 9 na A0, 0 na A1,
  potvrzení na A2, zrušení na A3, tlačítko proti zemi a 1k na 5 V.
