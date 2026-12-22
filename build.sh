#!/bin/bash
# Construit brumeos.iso.
#
# À lancer en administrateur sur Ubuntu 24.04 ou plus récent (PC, machine
# virtuelle ou WSL2). Prévoir 8 Go libres et une connexion Internet.
#
#     sudo bash build.sh          construction complète
#     sudo bash build.sh image    réutilise le système déjà téléchargé
#                                 (après avoir modifié rootfs/ ou boot/)
set -euo pipefail
umask 022

ICI=$(dirname "$(readlink -f "$0")")
[ "$(id -u)" = 0 ] || { echo "Lancez : sudo bash build.sh"; exit 1; }
# Espace de montage privé : rien ne reste monté sur la machine après coup.
if [ -z "${BRUME_NS:-}" ]; then
    exec env BRUME_NS=1 unshare --mount --propagation private bash "$ICI/build.sh" "$@"
fi

SUITE=resolute                                   # Ubuntu 26.04 LTS
MIROIR=${MIROIR:-http://archive.ubuntu.com/ubuntu}
TRAVAIL=${TRAVAIL:-/var/tmp/brume}
ISO=${ISO:-$ICI/brumeos.iso}
COMPRESSION=${COMPRESSION:-xz}
R=$TRAVAIL/rootfs
export DEBIAN_FRONTEND=noninteractive

dans() { chroot "$R" "$@"; }
monter() {
    mount -t proc proc "$R/proc"
    mount -t sysfs -o ro sys "$R/sys"
    mount --rbind /dev "$R/dev"
    cp --remove-destination /etc/resolv.conf "$R/etc/resolv.conf"
}
demonter() { umount -R "$R/proc" "$R/sys" "$R/dev"; }

echo "==> Outils"
apt-get update -q
apt-get install -y -q debootstrap squashfs-tools xorriso mtools \
    grub-common grub-pc-bin grub-efi-amd64-bin

if [ "${1:-}" != image ]; then
    echo "==> Système de base ($SUITE)"
    [ -e /usr/share/debootstrap/scripts/$SUITE ] ||
        ln -s gutsy /usr/share/debootstrap/scripts/$SUITE
    if [ -e "$R" ]; then
        echo "Le dossier $R existe déjà. Relancez « sudo bash build.sh image »,"
        echo "ou supprimez-le vous-même pour repartir de zéro."
        exit 1
    fi
    mkdir -p "$TRAVAIL"
    debootstrap --variant=minbase --components=main,universe "$SUITE" "$R" "$MIROIR"
    for poche in "$SUITE" "$SUITE-updates" "$SUITE-security"; do
        echo "deb $MIROIR $poche main universe"
    done > "$R/etc/apt/sources.list"
    printf '#!/bin/sh\nexit 101\n' > "$R/usr/sbin/policy-rc.d"
    chmod 755 "$R/usr/sbin/policy-rc.d"

    echo "==> Paquets"
    monter
    dans apt-get update -q
    dans apt-get -y -q dist-upgrade
    NOYAU=$(dans apt-cache depends linux-image-generic |
        sed -n 's/.*Depends: linux-image-\([0-9].*-generic\)$/\1/p' | head -n1)
    [ -n "$NOYAU" ] || { echo "Noyau introuvable"; exit 1; }
    dans apt-get install -y -q --no-install-recommends \
        "linux-image-$NOYAU" "linux-modules-$NOYAU" \
        $(grep -v '^#' "$ICI/packages.txt" | xargs)
else
    [ -d "$R/usr" ] || { echo "Faites d'abord : sudo bash build.sh"; exit 1; }
    monter
fi

echo "==> Configuration de Brume"
cp -r --no-preserve=mode,ownership "$ICI/rootfs/." "$R/"
cp "$ICI/configurer.sh" "$R/root/configurer.sh"
dans bash /root/configurer.sh
rm "$R/root/configurer.sh"
demonter

echo "==> Image ISO"
mkdir -p "$TRAVAIL/iso/live" "$TRAVAIL/iso/boot/grub"
cp "$(ls -v "$R"/boot/vmlinuz-* | tail -n1)" "$TRAVAIL/iso/live/vmlinuz"
cp "$(ls -v "$R"/boot/initrd.img-* | tail -n1)" "$TRAVAIL/iso/live/initrd.img"
cp "$ICI/boot/grub.cfg" "$TRAVAIL/iso/boot/grub/grub.cfg"
OPTIONS=(-comp "$COMPRESSION" -b 1M)
[ "$COMPRESSION" = xz ] && OPTIONS+=(-Xbcj x86)
mksquashfs "$R" "$TRAVAIL/iso/live/filesystem.squashfs" "${OPTIONS[@]}" \
    -noappend -no-progress -wildcards -e 'boot/initrd.img*' 'boot/vmlinuz*'
grub-mkrescue -o "$ISO" "$TRAVAIL/iso" -- -volid BRUMEOS

echo
ls -lh "$ISO"
sha256sum "$ISO"
