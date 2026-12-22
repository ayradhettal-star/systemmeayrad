#!/usr/bin/python3
"""Barre des tâches de Brume OS : menu, navigateur, clavier, Tor, réseau, heure."""
import datetime
import os
import subprocess
import zoneinfo

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

HEIGHT = 44
TOR_STATUS = os.environ.get("BRUME_TOR_STATUS", "/run/brume/tor")
LAYOUTS = {"ca": "Canadien français", "us": "Anglais (États-Unis)",
           "fr": "Français (AZERTY)"}
MONTHS = ("janvier février mars avril mai juin juillet août septembre "
          "octobre novembre décembre").split()

CSS = b"""
window.panneau { background: #121724; border-top: 1px solid #2c3550; }
.panneau button { background: transparent; color: #e6e9f2; border: none;
  box-shadow: none; text-shadow: none; border-radius: 8px; padding: 2px 12px; }
.panneau button:hover { background: #2a3350; }
.panneau button.menu label { font-weight: bold; letter-spacing: 2px; }
.panneau label { color: #e6e9f2; }
.panneau .tor-ok { color: #7bd88f; }
.panneau .tor-wait { color: #ffb454; }
"""


def run(*command):
    try:
        subprocess.Popen(command, start_new_session=True)
    except OSError as error:
        print(f"Impossible de lancer {command[0]} : {error}")


class Panel(Gtk.Window):
    def __init__(self):
        super().__init__(title="Panneau Brume")
        self.set_type_hint(Gdk.WindowTypeHint.DOCK)
        self.set_decorated(False)
        self.stick()
        self.get_style_context().add_class("panneau")
        try:
            self.zone = zoneinfo.ZoneInfo(
                os.environ.get("BRUME_TZ", "America/Toronto"))
        except (zoneinfo.ZoneInfoNotFoundError, ValueError):
            self.zone = datetime.timezone.utc
        self.layout = os.environ.get("BRUME_KBD", "ca")
        self.network_query = None

        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        box = Gtk.Box(spacing=8, margin_start=8, margin_end=8,
                      margin_top=4, margin_bottom=4)
        self.add(box)

        menu_button = self.button("◐ BRUME", self.open_menu)
        menu_button.get_style_context().add_class("menu")
        box.pack_start(menu_button, False, False, 0)
        box.pack_start(self.button(
            "Navigateur privé", lambda _b: run("brume-navigateur")),
            False, False, 0)
        box.pack_start(self.button(
            "Terminal", lambda _b: run("lxterminal")), False, False, 0)

        self.clock = Gtk.Label()
        self.tor = Gtk.Label()
        self.network = self.button("Réseau…", lambda _b: self.open_network())
        self.keyboard = self.button(self.layout.upper(), self.next_layout)
        self.keyboard.set_tooltip_text("Changer la disposition du clavier")
        power = Gtk.Button.new_from_icon_name("system-shutdown-symbolic",
                                              Gtk.IconSize.BUTTON)
        power.set_tooltip_text("Éteindre")
        power.connect("clicked", lambda _b: self.confirm(
            "Éteindre l'ordinateur ?", "poweroff"))
        box.pack_end(power, False, False, 0)
        box.pack_end(self.clock, False, False, 6)
        box.pack_end(self.network, False, False, 0)
        box.pack_end(self.keyboard, False, False, 0)
        box.pack_end(self.tor, False, False, 6)

        screen = self.get_screen()
        screen.connect("size-changed", self.place)
        screen.connect("monitors-changed", self.place)
        self.place()
        self.show_all()
        self.tick()
        self.check_network()
        GLib.timeout_add_seconds(1, self.tick)
        GLib.timeout_add_seconds(5, self.check_network)

    def button(self, label, action):
        button = Gtk.Button(label=label)
        button.connect("clicked", action)
        return button

    def place(self, *_args):
        display = Gdk.Display.get_default()
        monitor = display.get_primary_monitor() or display.get_monitor(0)
        area = monitor.get_geometry()
        self.set_size_request(area.width, HEIGHT)
        self.resize(area.width, HEIGHT)
        self.move(area.x, area.y + area.height - HEIGHT)

    def tick(self):
        now = datetime.datetime.now(self.zone)
        self.clock.set_text(now.strftime("%H:%M"))
        self.clock.set_tooltip_text(
            f"{now.day} {MONTHS[now.month - 1]} {now.year}")
        try:
            with open(TOR_STATUS, encoding="ascii") as f:
                progress = int(f.read().strip() or 0)
        except (OSError, ValueError):
            progress = 0
        style = self.tor.get_style_context()
        style.remove_class("tor-ok")
        style.remove_class("tor-wait")
        if progress >= 100:
            self.tor.set_text("● Tor")
            style.add_class("tor-ok")
        else:
            self.tor.set_text(f"◌ Tor {progress} %")
            style.add_class("tor-wait")
        return True

    def check_network(self):
        if self.network_query is None:
            try:
                self.network_query = Gio.Subprocess.new(
                    ["nmcli", "-t", "-f", "STATE", "general"],
                    Gio.SubprocessFlags.STDOUT_PIPE)
                self.network_query.communicate_utf8_async(
                    None, None, self.on_network)
            except GLib.Error:
                self.network_query = None
        return True

    def on_network(self, process, result):
        try:
            _ok, out, _err = process.communicate_utf8_finish(result)
        except GLib.Error:
            out = ""
        self.network_query = None
        state = (out or "").strip()
        # nmcli répond dans la langue du système
        if state.startswith(("connected", "connecté")):
            self.network.set_label("Réseau ✓")
        elif state.startswith(("connecting", "connexion")):
            self.network.set_label("Réseau…")
        else:
            self.network.set_label("Pas de réseau")

    def open_network(self):
        run("lxterminal", "--title=Réseau", "-e", "nmtui")

    def set_layout(self, code):
        self.layout = code
        self.keyboard.set_label(code.upper())
        run("setxkbmap", code)

    def next_layout(self, _button):
        codes = list(LAYOUTS)
        current = codes.index(self.layout) if self.layout in codes else -1
        self.set_layout(codes[(current + 1) % len(codes)])

    def open_menu(self, button):
        menu = Gtk.Menu()

        def item(label, action, parent=menu):
            entry = Gtk.MenuItem(label=label)
            entry.connect("activate", lambda _i: action())
            parent.append(entry)
            return entry

        item("Navigateur privé", lambda: run("brume-navigateur"))
        item("Terminal", lambda: run("lxterminal"))
        item("Réseau et Wi-Fi", self.open_network)
        keyboard = Gtk.MenuItem(label="Clavier")
        submenu = Gtk.Menu()
        for code, name in LAYOUTS.items():
            item(name, lambda c=code: self.set_layout(c), submenu)
        keyboard.set_submenu(submenu)
        menu.append(keyboard)
        menu.append(Gtk.SeparatorMenuItem())
        item("À propos de Brume OS", self.about)
        item("Redémarrer", lambda: self.confirm(
            "Redémarrer l'ordinateur ?", "reboot"))
        item("Éteindre", lambda: self.confirm(
            "Éteindre l'ordinateur ?", "poweroff"))
        menu.show_all()
        self.menu = menu   # référence gardée tant que le menu est ouvert
        menu.popup_at_widget(button, Gdk.Gravity.NORTH_WEST,
                             Gdk.Gravity.SOUTH_WEST, None)

    def dialog(self, title, text, buttons):
        dialog = Gtk.MessageDialog(transient_for=None, modal=True,
                                   message_type=Gtk.MessageType.QUESTION,
                                   buttons=buttons, text=title)
        dialog.format_secondary_text(text)
        dialog.set_position(Gtk.WindowPosition.CENTER)
        answer = dialog.run()
        dialog.destroy()
        return answer

    def confirm(self, question, verb):
        if self.dialog(question, "Tout ce qui est ouvert sera effacé.",
                       Gtk.ButtonsType.OK_CANCEL) == Gtk.ResponseType.OK:
            run("systemctl", verb)

    def about(self):
        self.dialog(
            "Brume OS 1.0",
            "Système « live » privé, basé sur Ubuntu 26.04 LTS.\n\n"
            "• Seul Tor peut accéder au réseau.\n"
            "• Rien n'est écrit sur l'ordinateur.\n"
            "• Tout disparaît à l'arrêt.",
            Gtk.ButtonsType.CLOSE)


if __name__ == "__main__":
    GLib.set_prgname("brume-panneau")
    Panel()
    Gtk.main()
