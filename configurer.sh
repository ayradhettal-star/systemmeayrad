#!/bin/bash
# Exécuté par build.sh À L'INTÉRIEUR du nouveau système (chroot).
set -euo pipefail
# Garde-fou : ce script nettoie le système où il tourne.
ischroot || { echo "À lancer uniquement par build.sh"; exit 1; }

# --- Identité -----------------------------------------------------------------
rm -f /etc/os-release
cat > /etc/os-release <<'FIN'
NAME="Brume OS"
PRETTY_NAME="Brume OS 1.0"
ID=brume
ID_LIKE="ubuntu debian"
VERSION_ID="1.0"
VERSION_CODENAME=resolute
FIN
echo 'Brume OS 1.0 \l' > /etc/issue
echo brume > /etc/hostname
printf '127.0.0.1 localhost brume\n::1 localhost\n' > /etc/hosts

# --- Langue et heure (le système reste en UTC, la barre affiche l'heure locale)
ln -sfn /usr/share/zoneinfo/Etc/UTC /etc/localtime
echo Etc/UTC > /etc/timezone
localedef -i fr_CA -f UTF-8 fr_CA.UTF-8
echo 'LANG=fr_CA.UTF-8' > /etc/locale.conf
echo 'LANG=fr_CA.UTF-8' > /etc/default/locale

# --- Droits des fichiers ajoutés ----------------------------------------------
chmod 755 /usr/lib/brume/{etat-tor,demarrage,navigateur.py,panneau.py} \
          /usr/bin/brume-navigateur /etc/nftables.conf

# --- Utilisateur du bureau : sans mot de passe, sans droits d'administrateur ---
id brume >/dev/null 2>&1 || useradd --create-home --shell /bin/bash brume
passwd --lock brume >/dev/null
passwd --lock root >/dev/null
cp -r /etc/skel/. /home/brume/
chown -R brume:brume /home/brume

# --- Bureau -------------------------------------------------------------------
printf 'allowed_users=console\nneeds_root_rights=auto\n' > /etc/X11/Xwrapper.config
python3 - <<'FIN'
import re
chemin = "/etc/xdg/openbox/rc.xml"
texte = open(chemin, encoding="utf-8").read()
texte = texte.replace("<name>Clearlooks</name>", "<name>Onyx</name>", 1)
texte = texte.replace("<number>4</number>", "<number>1</number>", 1)
texte = re.sub(r"(<margins>.*?<bottom>)0(</bottom>)", r"\g<1>44\2", texte,
               count=1, flags=re.S)
texte = texte.replace("<file>/var/lib/openbox/debian-menu.xml</file>", "")
open(chemin, "w", encoding="utf-8").write(texte)

import gi
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf
GdkPixbuf.Pixbuf.new_from_file("/usr/share/brume/fond.svg").savev(
    "/usr/share/brume/fond.png", "png", [], [])
FIN

# --- Services -----------------------------------------------------------------
systemctl enable nftables.service tor.service NetworkManager.service \
                 brume-etat-tor.service
systemctl set-default multi-user.target
systemctl mask swap.target apt-daily.timer apt-daily-upgrade.timer \
    fstrim.timer man-db.timer dpkg-db-backup.timer e2scrub_all.timer \
    motd-news.timer NetworkManager-wait-online.service

update-initramfs -u -k all

# --- Ménage -------------------------------------------------------------------
apt-get clean
rm -rf /var/lib/apt/lists/* /var/log/apt/* /var/log/*.log /tmp/* /var/tmp/* \
       /usr/share/man/* /usr/sbin/policy-rc.d
: > /etc/machine-id
rm -f /var/lib/dbus/machine-id /etc/resolv.conf
: > /etc/resolv.conf
