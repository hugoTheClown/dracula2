# Dracula jukebox

Jukebox pro malý počítač s Debianem 12 (Intel NUC). Hosté vybírají písně číslem na klávesnici
připojené přes Arduino, nebo v mobilu přes web.

Původní verze pro Raspberry Pi je pod tagem [`v1-raspberry`](../../tree/v1-raspberry).

## Pravidla

- Fronta hraje **v pořadí, v jakém byly písně zadány**. Prioritní písně od správce jdou před ostatní.
- Píseň nejde vybrat, když právě hraje, už čeká ve frontě, nebo začala hrát před méně než **15 minutami**.
- Když je fronta prázdná, jukebox sám pustí **náhodnou píseň s nejmenším počtem přehrání**.
  Písně, které nedávno hrály, přitom vynechá. Pokud nedávno hrály všechny, pustí tu nejdávnější.
- Počet přehrání se zvýší při spuštění písně. Soubor, který nejde přehrát, se nepočítá.

## Instalace

```
git clone https://github.com/hugoTheClown/dracula2.git
cd dracula2
./install.sh
```

Skript spouštěj jako běžný uživatel, o heslo pro `sudo` si řekne sám. Nainstaluje balíčky, nechá tě
zvolit heslo správce, zapne službu a nastaví Apache (výchozí stránku Apache vypne). Potom počítač
jednou restartuj, aby začalo platit právo na sériový port. Jukebox pak nabíhá sám i bez přihlášení.

Web běží na `http://<adresa počítače>/`.

## Zabezpečení a provoz bez monitoru

```
./secure.sh              # firewall, bezpečnostní aktualizace, SSH bez roota, watchdog
./secure.sh --headless   # totéž a navíc vypne grafickou plochu
./secure.sh --desktop    # plochu zase zapne
```

Web a SSH jsou pak dostupné jen z místní sítě. Port 80 ani 22 na routeru nepřesměrovávej do internetu.
Aby se počítač po výpadku proudu sám zapnul, nastav v BIOSu *After Power Failure: Power On*.

## Data

Všechno je v `~/jukebox`, mimo repozitář:

| Cesta | Obsah |
|---|---|
| `music/` | hudba, i v podsložkách (mp3, flac, ogg, opus, m4a, wav) |
| `jukebox.db` | SQLite: písně, počty přehrání, fronta, historie |
| `backup/` | denní zálohy databáze, posledních 14 |
| `config.ini` | nastavení, vzor je v `config.example.ini` |
| `password.key`, `secret.key` | otisk hesla správce a klíč pro přihlášení |

**Hudba se nezálohuje**, měj ji ještě někde jinde.

### Přidání písní

Zkopíruj soubory do `~/jukebox/music` (třeba přes SFTP), do minuty se objeví. Nebo je nahraj na webu
jako správce. Název a interpret se berou z tagů, jinak z názvu souboru `Interpret - Název.mp3`.

Každá píseň má trojmístné číslo `100` až `999`. Soubor pojmenovaný jen číslem (`125.mp3`) dostane toto číslo, pokud je volné. Ostatní dostanou další
v pořadí. Číslo, název i interpreta může správce na webu změnit. Když soubor smažeš, píseň zmizí
z nabídky, ale číslo jí zůstane pro případ, že se vrátí.

## Web

- **Každý:** co hraje, fronta, seznam písní, hledání (i bez diakritiky), zařazení do fronty.
- **Správce:** přednost, odebrání z fronty, přeskočení, pauza, hlasitost, nahrávání a úprava písní.

Heslo správce změníš ve složce repozitáře příkazem `python3 -m jukebox password`. Web běží bez
šifrování (HTTP), je určený jen pro domácí síť.

## Arduino

Arduino Nano s klávesnicí (`0`–`9`, potvrzení, zrušení) a LED maticí, která ukazuje zadané číslo.

| Pin | Zapojení |
|---|---|
| A0 | klávesnice, každé tlačítko má jiné napětí |
| D10, D11, D13 | LED matice 4× 8×8 s MAX7219 (CS, DIN, CLK) |

- `arduino/original/flash.hex`: program přečtený z původního Arduina, přesná záloha.
- `arduino/jukebox_keypad`: zdrojový kód zrekonstruovaný z této zálohy. Jde přeložit, ale na
  skutečném Arduinu zatím nebyl vyzkoušený. Potřebuje knihovny **MD_MAX72XX** a **MD_MAXPanel**.

Nahrání zálohy do nového Nana (ATmega328P, starý bootloader):

```
systemctl --user stop jukebox
avrdude -p m328p -c arduino -P /dev/ttyUSB0 -b 57600 -U flash:w:arduino/original/flash.hex:i
systemctl --user start jukebox
```

Číslo musí mít tři číslice: Arduino počítá první zadanou jako stovky, takže `1` znamená 100.
Po potvrzení pošle řádek `SONG:125` (9600 baud), jukebox přijme i samotné `125`. Odpoví jedním
řádkem, který ale původní program nečte:

| Odpověď | Význam |
|---|---|
| `OK 125` | zařazeno |
| `QUEUED 125` | už čeká ve frontě |
| `PLAYING 125` | právě hraje |
| `WAIT 540` | hrála nedávno, půjde za 540 sekund |
| `FULL` | fronta je plná |
| `NONE` | takové číslo neexistuje |

Port se najde sám. Když ne, nastav ho v `config.ini`.

## Když něco nejde

```
systemctl --user status jukebox        # běží?
journalctl --user -u jukebox -f        # co dělá
systemctl --user restart jukebox       # restart, třeba po změně config.ini
wpctl status                           # kam jde zvuk (hvězdička u Sinks)
wpctl set-default <číslo>              # přepnout zvukový výstup
```

Obnova databáze ze zálohy:

```
systemctl --user stop jukebox
rm -f ~/jukebox/jukebox.db-wal ~/jukebox/jukebox.db-shm
cp ~/jukebox/backup/jukebox-RRRR-MM-DD.db ~/jukebox/jukebox.db
systemctl --user start jukebox
```

## Vývoj

Python (Flask, waitress), SQLite a mpv, web je obyčejné HTML, CSS a JavaScript.

```
python3 -m unittest
```

| Soubor | Co dělá |
|---|---|
| `jukebox/db.py` | databáze a pravidla fronty |
| `jukebox/player.py` | přehrávání přes mpv |
| `jukebox/keypad.py` | čtení z Arduina |
| `jukebox/library.py` | hlídání složky s hudbou, zálohy |
| `jukebox/web.py` | web a API |
