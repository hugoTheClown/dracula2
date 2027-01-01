#!/bin/bash
# Zabezpeci jukebox pro provoz bez monitoru. Spoustej jako bezny uzivatel.
#   ./secure.sh             firewall, aktualizace, SSH, samocinny restart pri zatuhnuti
#   ./secure.sh --headless  navic vypne grafickou plochu (od pristiho startu)
#   ./secure.sh --desktop   grafickou plochu zase zapne
set -euo pipefail
case "${1:-}" in
    --desktop) sudo systemctl set-default graphical.target; echo "Plocha nabehne po restartu."; exit ;;
    --headless|"") ;;
    *) sed -n '2,5p' "$0"; exit 1 ;;
esac

sudo apt-get update
sudo apt-get install -y ufw unattended-upgrades

echo "== Firewall: SSH a web jen z mistni site"
sudo ufw default deny incoming
sudo ufw default allow outgoing
for net in 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16; do
    sudo ufw allow from "$net" to any port 22 proto tcp
    sudo ufw allow from "$net" to any port 80 proto tcp
done
sudo ufw --force enable

echo "== Automaticke bezpecnostni aktualizace"
sudo tee /etc/apt/apt.conf.d/20auto-upgrades > /dev/null <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF

echo "== SSH: root se neprihlasi"
printf 'PermitRootLogin no\nX11Forwarding no\n' | sudo tee /etc/ssh/sshd_config.d/10-jukebox.conf > /dev/null
sudo sshd -t
sudo systemctl reload ssh

echo "== Pri zatuhnuti nebo padu jadra se pocitac sam restartuje"
sudo mkdir -p /etc/systemd/system.conf.d /etc/systemd/journald.conf.d
printf '[Manager]\nRuntimeWatchdogSec=30\n' | sudo tee /etc/systemd/system.conf.d/10-jukebox.conf > /dev/null
echo 'kernel.panic = 10' | sudo tee /etc/sysctl.d/90-jukebox.conf > /dev/null
printf '[Journal]\nSystemMaxUse=200M\n' | sudo tee /etc/systemd/journald.conf.d/10-jukebox.conf > /dev/null

if [ "${1:-}" = "--headless" ]; then
    sudo systemctl set-default multi-user.target
    echo "Od pristiho startu pobezi bez plochy. Zpatky: ./secure.sh --desktop"
fi
echo
sudo ufw status
echo "Hotovo. Vse zacne platit po restartu."
