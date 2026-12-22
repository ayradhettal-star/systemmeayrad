# Brume OS : ouvrir le bureau automatiquement sur la première console.
if [ -z "$DISPLAY" ] && [ "$(tty)" = /dev/tty1 ]; then
    startx -- -nolisten tcp vt1 > /tmp/session.log 2>&1
    echo "Le bureau s'est fermé. Tapez « startx » pour le relancer."
fi
