#!/bin/bash
# Nainstaluje jukebox na Debian 12. Spoustej jako bezny uzivatel, ne pres sudo.
# Jde spustit opakovane, data v ~/jukebox zustanou.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

if [ "$(id -u)" = 0 ]; then
    echo "Spust to bez sudo, o heslo si skript rekne sam." >&2
    exit 1
fi

echo "== Balicky"
sudo apt-get update
sudo apt-get install -y python3-flask python3-waitress python3-serial python3-mutagen mpv apache2

echo "== Prava: seriovy port a beh bez prihlaseni"
sudo usermod -aG dialout "$USER"
sudo loginctl enable-linger "$USER"

echo "== Data v ~/jukebox"
mkdir -p ~/jukebox/music
[ -e ~/jukebox/config.ini ] || cp config.example.ini ~/jukebox/config.ini
[ -e ~/jukebox/password.key ] || python3 -m jukebox password

echo "== Sluzba"
mkdir -p ~/.config/systemd/user
sed "s|@REPO@|$PWD|" deploy/jukebox.service > ~/.config/systemd/user/jukebox.service
systemctl --user daemon-reload
systemctl --user enable jukebox
systemctl --user restart jukebox

echo "== Apache"
sudo cp deploy/apache.conf /etc/apache2/sites-available/jukebox.conf
sudo a2enmod -q proxy proxy_http
sudo a2dissite -q 000-default || true
sudo a2ensite -q jukebox
sudo apache2ctl configtest
sudo systemctl restart apache2

echo
echo "Hotovo. Web: http://$(hostname -I | awk '{print $1}')/"
echo "Kvuli pravum na Arduino pocitac jednou restartuj."
