# Brume OS 1.0

Un petit système d'exploitation « live » (basé sur Ubuntu 26.04 LTS) avec son
propre navigateur privé. Il démarre depuis une clé USB ou dans une machine
virtuelle, sans rien installer.

- **Tout passe par Tor.** Le pare-feu refuse toute connexion qui ne vient pas
  du service Tor, y compris les requêtes DNS.
- **Rien n'est conservé.** Pas d'historique, de cookies ni de cache sur le
  disque. Tout disparaît à l'arrêt, y compris le mot de passe Wi-Fi.
- **Nouvelle identité** (Ctrl+Maj+U) : le navigateur oublie tout et change de
  circuit Tor.
- **HTTPS d'abord** : une page en HTTP n'est chargée que si vous l'acceptez
  (les adresses .onion exceptées, déjà chiffrées).

## Recoller l'image (si vous l'avez reçue en deux morceaux)

Mettez `brumeos.iso.001` et `brumeos.iso.002` dans le même dossier.

- **Windows** : dans l'Explorateur, ouvrez ce dossier, tapez `cmd` dans la barre
  d'adresse, puis Entrée, et lancez :
  `copy /b brumeos.iso.001+brumeos.iso.002 brumeos.iso`
- **Mac ou Linux** : dans un terminal ouvert dans ce dossier :
  `cat brumeos.iso.001 brumeos.iso.002 > brumeos.iso`

Le fichier obtenu doit faire exactement 787 593 216 octets.

## Essayer dans VirtualBox (le plus simple)

1. Nouvelle machine : type *Linux*, version *Ubuntu (64 bits)*.
2. Mémoire : 3 Go ou plus. Aucun disque dur n'est nécessaire.
3. Choisir `brumeos.iso` comme CD/DVD, puis démarrer.

## Mettre sur une clé USB

La clé sera **entièrement effacée**.

- Windows ou Mac : [Rufus](https://rufus.ie) ou
  [balenaEtcher](https://etcher.balena.io).
- Linux : `sudo dd if=brumeos.iso of=/dev/sdX bs=4M status=progress`
  (remplacez `sdX` par la clé, en vérifiant deux fois).

Redémarrez ensuite l'ordinateur sur la clé (souvent F12, F9 ou Échap).
**Secure Boot doit être désactivé** dans les réglages du PC.

## Utiliser

- L'indicateur **Tor** passe au vert quand la connexion est prête.
- **Réseau** (en bas à droite) : pour choisir un réseau Wi-Fi.
- **CA / US / FR** : disposition du clavier.
- **JavaScript** : à désactiver pour les sites peu sûrs.
- Si Tor reste bloqué : vérifiez l'heure du PC (réglage BIOS) et que le réseau
  n'interdit pas Tor.

## Limites à connaître

- Ce n'est **pas** l'équivalent de [Tails](https://tails.net) ni du navigateur
  Tor : l'empreinte du navigateur est moins bien masquée et le système n'a
  subi aucun audit. Si votre sécurité en dépend, utilisez Tails.
- Pas de son, pas de téléchargements, pas d'installation sur le disque.
- Le système ne se met pas à jour tout seul : reconstruisez l'image de temps en
  temps pour obtenir les correctifs de sécurité.

## Construire ou modifier l'image

Sur Ubuntu 24.04 ou plus récent (PC, machine virtuelle ou WSL2), avec 8 Go
libres :

    sudo bash build.sh          # construction complète, donne brumeos.iso
    sudo bash build.sh image    # après avoir modifié rootfs/ ou boot/

Pour repartir de zéro, supprimez d'abord le dossier `/var/tmp/brume`.

| Fichier | Rôle |
| --- | --- |
| `rootfs/usr/lib/brume/navigateur.py` | le navigateur |
| `rootfs/usr/lib/brume/panneau.py` | la barre des tâches |
| `rootfs/etc/nftables.conf` | le pare-feu |
| `rootfs/etc/tor/torrc` | la configuration de Tor |
| `boot/grub.cfg` | le menu de démarrage |
| `packages.txt` | les logiciels installés |
