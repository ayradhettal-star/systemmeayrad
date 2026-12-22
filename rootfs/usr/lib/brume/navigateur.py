#!/usr/bin/python3
"""Brume : le navigateur privé de Brume OS.

Trois règles :
  1. tout le trafic passe par Tor (proxy SOCKS5 local, noms résolus par Tor) ;
  2. la session est éphémère : ni historique, ni cookies, ni cache sur le disque ;
  3. « Nouvelle identité » relance tout, avec de nouveaux circuits Tor.

Le pare-feu du système (/etc/nftables.conf) bloque de son côté toute connexion
qui ne passe pas par Tor : une erreur ici ne suffit pas à dévoiler l'adresse IP.
"""
import html
import json
import os
import re
import secrets
import shutil
import sys
import tempfile
import time
import urllib.parse

# Un fuseau horaire neutre pour les sites visités (avant de charger WebKit).
os.environ["TZ"] = "UTC"
time.tzset()
os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango, WebKit2  # noqa: E402

TOR_PROXY = os.environ.get("BRUME_SOCKS", "127.0.0.1:9050")
TOR_STATUS = os.environ.get("BRUME_TOR_STATUS", "/run/brume/tor")
HOME_URI = "brume://accueil"
HTTP_LINK = "brume://continuer-en-http"
ALLOWED_SCHEMES = {"http", "https", "brume", "about", "blob", "data"}

CSS = b"""
.brume-bar { background: #1b2130; padding: 6px; border-bottom: 1px solid #2c3550; }
.brume-bar button { background: #262e44; color: #e6e9f2; border: none;
  box-shadow: none; text-shadow: none; border-radius: 8px; min-height: 30px; }
.brume-bar button:hover { background: #333e5c; }
.brume-bar button:disabled { color: #5f6884; }
.brume-bar button:checked { background: #3d5a80; }
.brume-bar entry { background: #0f131d; color: #e6e9f2; border: 1px solid #2c3550;
  border-radius: 8px; min-height: 30px; }
.brume-bar entry progress { border-color: #8ecae6; }
.tor-ok { color: #7bd88f; font-weight: bold; }
.tor-wait { color: #ffb454; font-weight: bold; }
notebook header { background: #121724; }
notebook tab { padding: 2px 8px; color: #9aa3bd; }
notebook tab:checked { color: #ffffff; }
"""

PAGE_STYLE = """
<meta charset="utf-8">
<style>
  body { margin:0; min-height:100vh; display:flex; align-items:center;
         justify-content:center; background:#111623; color:#e6e9f2;
         font:16px/1.5 'DejaVu Sans', sans-serif; }
  main { width:min(620px, 90vw); text-align:center; }
  h1 { font-size:44px; margin:0 0 4px; letter-spacing:6px; font-weight:300; }
  h2 { font-weight:400; }
  p { color:#aab3cc; }
  input { width:100%; box-sizing:border-box; padding:14px 18px; font-size:17px;
          border-radius:12px; border:1px solid #333e5c; background:#1b2130; color:#fff; }
  a { color:#8ecae6; }
  code { word-break:break-all; color:#ffb454; }
  #tor { display:inline-block; margin:14px 0 22px; padding:4px 14px;
         border-radius:20px; background:#1b2130; color:#ffb454; }
  #tor.ok { color:#7bd88f; }
  small { display:block; margin-top:34px; color:#76809c; }
</style>
"""


def tor_progress():
    """Pourcentage de connexion au réseau Tor, écrit par brume-torstatus."""
    try:
        with open(TOR_STATUS, encoding="ascii") as f:
            return max(0, min(100, int(f.read().strip() or 0)))
    except (OSError, ValueError):
        return 0


def tor_label(progress):
    if progress >= 100:
        return "● Tor connecté"
    return f"◌ Connexion à Tor… {progress} %"


def is_onion(uri):
    host = urllib.parse.urlsplit(uri).hostname or ""
    return host.endswith(".onion")


class Browser(Gtk.Window):
    def __init__(self):
        super().__init__(title="Brume")
        self.set_default_size(1100, 720)
        self.maximize()
        self.http_allowed = set()   # sites acceptés en HTTP (mémoire seulement)
        self.http_offer = {}        # onglet -> adresse HTTP proposée après échec
        self.content = WebKit2.UserContentManager()
        self.filter_dir = tempfile.mkdtemp(
            prefix="brume-", dir=os.environ.get("XDG_RUNTIME_DIR"))
        self.filters = WebKit2.UserContentFilterStore.new(self.filter_dir)
        self.apply_https_rules()
        self.context = self._make_context()
        self.settings = self._make_settings()
        self._build_ui()
        self.connect("destroy", self.on_destroy)
        self.connect("key-press-event", self.on_key)
        self.new_tab(HOME_URI)
        GLib.timeout_add_seconds(1, self.refresh_tor)
        self.refresh_tor()

    # ------------------------------------------------------------------ moteur
    def _make_context(self):
        context = WebKit2.WebContext.new_ephemeral()
        context.set_sandbox_enabled(True)

        # Identifiants SOCKS aléatoires : Tor utilise des circuits distincts
        # pour chaque couple identifiant / mot de passe (IsolateSOCKSAuth).
        user, password = secrets.token_hex(8), secrets.token_hex(8)
        proxy = WebKit2.NetworkProxySettings.new(
            f"socks5://{user}:{password}@{TOR_PROXY}", None)
        data = context.get_website_data_manager()
        data.set_network_proxy_settings(WebKit2.NetworkProxyMode.CUSTOM, proxy)
        data.set_tls_errors_policy(WebKit2.TLSErrorsPolicy.FAIL)

        context.get_cookie_manager().set_accept_policy(
            WebKit2.CookieAcceptPolicy.NO_THIRD_PARTY)
        context.set_spell_checking_enabled(False)
        context.set_preferred_languages(["fr", "en"])
        context.register_uri_scheme("brume", self.on_internal_page)
        context.get_security_manager().register_uri_scheme_as_secure("brume")
        context.connect("download-started", self.on_download)
        return context

    def _make_settings(self):
        settings = WebKit2.Settings()
        # Ne pas annoncer la distribution (« Ubuntu ») aux sites visités.
        settings.set_user_agent(settings.get_user_agent().replace(" Ubuntu;", ""))
        wanted = {
            "enable-webrtc": False,            # évite les fuites d'adresse IP
            "enable-media-stream": False,      # ni caméra ni micro
            "enable-webgl": False,             # limite l'empreinte matérielle
            "enable-dns-prefetching": False,
            "enable-developer-extras": False,
            "javascript-can-open-windows-automatically": False,
            "hardware-acceleration-policy": WebKit2.HardwareAccelerationPolicy.NEVER,
        }
        for name, value in wanted.items():
            if settings.find_property(name):
                settings.set_property(name, value)
        return settings

    def apply_https_rules(self):
        """HTTPS d'abord : un nœud de sortie Tor peut lire ou modifier le HTTP.

        Le moteur réécrit http:// en https:// AVANT tout envoi, y compris pour
        les images et les cadres. Exceptions : les services .onion (déjà
        chiffrés de bout en bout) et les sites acceptés par l'utilisateur.
        """
        exceptions = [r"^http://[^/@]*\.onion[:/]"] + [
            "^http://" + re.sub(r"([.\[\]])", r"\\\1", host) + "[:/]"
            for host in sorted(self.http_allowed)]
        rules = [{"trigger": {"url-filter": "^http://"},
                  "action": {"type": "make-https"}},
                 # make-https ignore les ports inhabituels : on les bloque.
                 {"trigger": {"url-filter": "^http://[^/]*:[0-9]+/"},
                  "action": {"type": "block"}}]
        rules += [{"trigger": {"url-filter": pattern},
                   "action": {"type": "ignore-previous-rules"}}
                  for pattern in exceptions]
        done = []

        def saved(store, result):
            try:
                done.append(store.save_finish(result))
            except GLib.Error as error:
                done.append(error)

        self.filters.save("https", GLib.Bytes.new(json.dumps(rules).encode()),
                          None, saved)
        while not done:
            GLib.MainContext.default().iteration(True)
        if isinstance(done[0], GLib.Error):
            sys.exit(f"Règles HTTPS refusées : {done[0].message}")
        self.content.remove_all_filters()
        self.content.add_filter(done[0])

    def on_destroy(self, _window):
        shutil.rmtree(self.filter_dir, ignore_errors=True)
        Gtk.main_quit()

    # --------------------------------------------------------------- interface
    def _build_ui(self):
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.add(root)
        self.bar = Gtk.Box(spacing=6)
        self.bar.get_style_context().add_class("brume-bar")
        root.pack_start(self.bar, False, False, 0)

        def button(label, tip, action):
            b = Gtk.Button(label=label)
            b.set_tooltip_text(tip)
            b.connect("clicked", lambda _b: action())
            self.bar.pack_start(b, False, False, 0)
            return b

        self.back = button("←", "Page précédente (Alt+Gauche)",
                           lambda: self.view().go_back())
        self.forward = button("→", "Page suivante (Alt+Droite)",
                              lambda: self.view().go_forward())
        self.reload = button("⟳", "Recharger (F5)", self.reload_or_stop)
        button("⌂", "Accueil", lambda: self.view().load_uri(HOME_URI))

        self.entry = Gtk.Entry()
        self.entry.set_placeholder_text("Rechercher ou saisir une adresse")
        self.entry.connect("activate", self.on_entry)
        self.bar.pack_start(self.entry, True, True, 0)

        self.tor = Gtk.Label()
        self.bar.pack_start(self.tor, False, False, 6)

        self.js = Gtk.ToggleButton(label="JavaScript")
        self.js.set_active(True)
        self.js.set_tooltip_text("Désactiver pour plus de sécurité")
        self.js.connect("toggled", self.on_js_toggled)
        self.bar.pack_start(self.js, False, False, 0)
        button("+", "Nouvel onglet (Ctrl+T)", lambda: self.new_tab(HOME_URI))
        button("Nouvelle identité", "Tout effacer et changer de circuit Tor "
               "(Ctrl+Maj+U)", self.new_identity)

        self.info = Gtk.InfoBar()
        self.info.set_show_close_button(True)
        self.info.connect("response", lambda bar, _r: bar.hide())
        self.info_label = Gtk.Label()
        self.info_label.set_line_wrap(True)
        self.info.get_content_area().add(self.info_label)
        self.info.set_no_show_all(True)
        root.pack_start(self.info, False, False, 0)

        self.tabs = Gtk.Notebook()
        self.tabs.set_scrollable(True)
        self.tabs.connect("switch-page", lambda _n, page, _i: self.sync(page))
        root.pack_start(self.tabs, True, True, 0)

    def view(self):
        return self.tabs.get_nth_page(self.tabs.get_current_page())

    def notify(self, text):
        self.info_label.set_text(text)
        self.info_label.show()
        self.info.show()

    def new_tab(self, uri=None, related=None, focus=True):
        if related is None:
            view = WebKit2.WebView(web_context=self.context,
                                   user_content_manager=self.content)
        else:
            view = WebKit2.WebView.new_with_related_view(related)
        view.set_settings(self.settings)

        label = Gtk.Label(label="Nouvel onglet")
        label.set_ellipsize(Pango.EllipsizeMode.END)
        label.set_width_chars(18)
        close = Gtk.Button.new_from_icon_name("window-close-symbolic",
                                              Gtk.IconSize.MENU)
        close.set_relief(Gtk.ReliefStyle.NONE)
        close.connect("clicked", lambda _b: self.close_tab(view))
        header = Gtk.Box(spacing=4)
        header.pack_start(label, True, True, 0)
        header.pack_start(close, False, False, 0)
        header.show_all()

        view.connect("decide-policy", self.on_policy)
        view.connect("create", self.on_create)
        view.connect("close", self.close_tab)
        view.connect("permission-request", self.on_permission)
        view.connect("load-failed", self.on_load_failed)
        view.connect("load-failed-with-tls-errors", self.on_tls_error)
        view.connect("web-process-terminated", lambda *_: self.notify(
            "La page a cessé de fonctionner. Rechargez-la."))
        view.connect("enter-fullscreen", lambda *_: self.fullscreen_ui(True))
        view.connect("leave-fullscreen", lambda *_: self.fullscreen_ui(False))
        view.connect("notify::title", lambda v, _p: (
            label.set_text(v.get_title() or "Nouvel onglet"), self.sync(v)))
        for prop in ("uri", "is-loading", "estimated-load-progress"):
            view.connect(f"notify::{prop}", lambda v, _p: self.sync(v))

        view.show()
        index = self.tabs.append_page(view, header)
        self.tabs.set_tab_reorderable(view, True)
        self.tabs.set_show_tabs(self.tabs.get_n_pages() > 1)
        if focus:
            self.tabs.set_current_page(index)
        if uri:
            view.load_uri(uri)
        if uri == HOME_URI:
            self.entry.grab_focus()
        return view

    def close_tab(self, view):
        if self.tabs.get_n_pages() == 1:
            view.load_uri(HOME_URI)
            return
        self.tabs.remove_page(self.tabs.page_num(view))
        view.destroy()
        self.tabs.set_show_tabs(self.tabs.get_n_pages() > 1)

    def sync(self, view):
        """Met la barre d'outils à jour d'après l'onglet visible."""
        if self.tabs.get_current_page() < 0 or view is not self.view():
            return
        uri = view.get_uri() or ""
        if not self.entry.is_focus() or view.is_loading():
            self.entry.set_text("" if uri.startswith("brume:") else uri)
        loading = view.is_loading()
        self.entry.set_progress_fraction(
            view.get_estimated_load_progress() if loading else 0)
        self.reload.set_label("✕" if loading else "⟳")
        self.back.set_sensitive(view.can_go_back())
        self.forward.set_sensitive(view.can_go_forward())
        title = view.get_title()
        self.set_title(f"{title} - Brume" if title else "Brume")

    def fullscreen_ui(self, on):
        self.bar.set_visible(not on)
        self.tabs.set_show_tabs(not on and self.tabs.get_n_pages() > 1)
        return False

    def refresh_tor(self):
        progress = tor_progress()
        self.tor.set_text(tor_label(progress))
        style = self.tor.get_style_context()
        style.remove_class("tor-ok")
        style.remove_class("tor-wait")
        style.add_class("tor-ok" if progress >= 100 else "tor-wait")
        for i in range(self.tabs.get_n_pages()):
            view = self.tabs.get_nth_page(i)
            if view.get_uri() == HOME_URI:
                script = (
                    "var t=document.getElementById('tor'); if (t) {"
                    f"t.textContent={tor_label(progress)!r};"
                    f"t.className={'ok' if progress >= 100 else ''!r}; }}")
                view.evaluate_javascript(script, -1, None, None, None, None)
        return True

    # ----------------------------------------------------------------- actions
    def address_to_uri(self, text):
        text = text.strip()
        lower = text.lower()
        if lower.startswith(("http://", "https://", "brume://", "about:")):
            return text
        host = lower.split("/", 1)[0]
        if " " not in text and "." in host:
            return ("http://" if host.split(":")[0].endswith(".onion")
                    else "https://") + text
        base = ("https://duckduckgo.com/?q=" if self.js.get_active()
                else "https://html.duckduckgo.com/html/?q=")
        return base + urllib.parse.quote_plus(text)

    def on_entry(self, entry):
        if entry.get_text().strip():
            self.view().load_uri(self.address_to_uri(entry.get_text()))
            self.view().grab_focus()

    def reload_or_stop(self):
        if self.view().is_loading():
            self.view().stop_loading()
        else:
            self.view().reload()

    def on_js_toggled(self, button):
        self.settings.set_enable_javascript(button.get_active())
        self.view().reload()

    def new_identity(self):
        # Le moyen le plus sûr de tout oublier : remplacer le processus entier.
        shutil.rmtree(self.filter_dir, ignore_errors=True)
        os.execv(sys.executable, [sys.executable, os.path.abspath(__file__)])

    def on_key(self, _window, event):
        ctrl = bool(event.state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(event.state & Gdk.ModifierType.SHIFT_MASK)
        alt = bool(event.state & Gdk.ModifierType.MOD1_MASK)
        key = Gdk.keyval_name(event.keyval).lower()
        if ctrl and shift and key == "u":
            self.new_identity()
        elif ctrl and key == "t":
            self.new_tab(HOME_URI)
        elif ctrl and key == "w":
            self.close_tab(self.view())
        elif ctrl and key == "l":
            self.entry.grab_focus()
        elif ctrl and key == "q":
            self.destroy()
        elif key == "f5" or (ctrl and key == "r"):
            self.view().reload()
        elif alt and key == "left":
            self.view().go_back()
        elif alt and key == "right":
            self.view().go_forward()
        else:
            return False
        return True

    # ------------------------------------------------------- décisions du moteur
    def on_policy(self, view, decision, kind):
        if kind == WebKit2.PolicyDecisionType.RESPONSE:
            if not decision.is_mime_type_supported():
                decision.ignore()
                self.on_download(None, None)
                return True
            return False

        uri = decision.get_navigation_action().get_request().get_uri()
        parts = urllib.parse.urlsplit(uri)
        if uri == HTTP_LINK:
            decision.ignore()
            if view in self.http_offer:
                GLib.idle_add(self.show_http_warning, view,
                              self.http_offer[view])
            return True
        if parts.scheme not in ALLOWED_SCHEMES:
            decision.ignore()
            self.notify(f"Adresse bloquée ({parts.scheme}:) : Brume n'ouvre "
                        "que des pages web.")
            return True
        return False

    def on_create(self, view, _action):
        return self.new_tab(related=view)

    def on_permission(self, _view, request):
        request.deny()     # position, notifications, caméra, micro, etc.
        return True

    def on_download(self, _context, download):
        if download is not None:
            download.cancel()
        self.notify("Les téléchargements sont désactivés : Brume n'écrit rien "
                    "sur l'ordinateur.")

    # ------------------------------------------------------------- pages Brume
    def on_internal_page(self, request):
        progress = tor_progress()
        ok = "ok" if progress >= 100 else ""
        body = f"""<!doctype html><title>Accueil</title>{PAGE_STYLE}<main>
<h1>BRUME</h1>
<div id="tor" class="{ok}">{tor_label(progress)}</div>
<form action="https://duckduckgo.com/">
  <input name="q" placeholder="Rechercher avec DuckDuckGo" autocomplete="off">
</form>
<p>Tout passe par Tor. Rien n'est conservé.<br>
« Nouvelle identité » efface tout et change de circuit.</p>
<p><a href="https://check.torproject.org/">Vérifier ma connexion Tor</a></p>
<small>Brume ne masque pas l'empreinte du navigateur aussi bien que le
navigateur Tor officiel. Si votre sécurité en dépend, utilisez Tails.</small>
</main>"""
        data = body.encode()
        stream = Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(data))
        request.finish(stream, len(data), "text/html")

    def show_error(self, view, uri, title, detail, extra=""):
        page = (f"<!doctype html><title>{html.escape(title)}</title>{PAGE_STYLE}"
                f"<main><h2>{html.escape(title)}</h2>"
                f"<p><code>{html.escape(uri)}</code></p>"
                f"<p>{html.escape(detail)}</p>{extra}</main>")
        view.load_alternate_html(page, uri, None)

    def show_http_warning(self, view, uri):
        """Le site ne répond pas en HTTPS : on demande avant de continuer."""
        dialog = Gtk.MessageDialog(
            transient_for=self, modal=True, message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.NONE,
            text="Connexion non chiffrée")
        host = urllib.parse.urlsplit(uri).hostname
        dialog.format_secondary_text(
            f"Continuer vers {host} sans chiffrement ? Le nœud de sortie Tor "
            "pourrait lire ou modifier ce que vous envoyez.")
        dialog.add_button("Annuler", Gtk.ResponseType.CANCEL)
        dialog.add_button("Continuer en HTTP", Gtk.ResponseType.ACCEPT)
        answer = dialog.run()
        dialog.destroy()
        if answer == Gtk.ResponseType.ACCEPT:
            self.http_allowed.add(host)
            self.apply_https_rules()
            view.load_uri(uri)
        return False

    def on_load_failed(self, view, _event, uri, error):
        if (error.matches(WebKit2.NetworkError.quark(),
                          WebKit2.NetworkError.CANCELLED)
                or error.matches(
                    WebKit2.PolicyError.quark(),
                    WebKit2.PolicyError.FRAME_LOAD_INTERRUPTED_BY_POLICY_CHANGE)):
            return True
        parts = urllib.parse.urlsplit(uri)
        connected = tor_progress() >= 100
        if not connected:
            detail = ("Tor n'est pas encore connecté. Attendez que l'indicateur "
                      "passe au vert, puis rechargez.")
        elif "content blocker" in error.message:
            detail = ("Brume bloque les adresses HTTP non chiffrées qui "
                      "utilisent un port inhabituel.")
        elif "SOCKS" in error.message:
            detail = ("Tor n'a pas pu joindre ce site. Il est peut-être hors "
                      "ligne, ou l'adresse est erronée.")
        else:
            detail = error.message
        extra = ""
        if connected and parts.scheme in ("http", "https") and not is_onion(uri):
            self.http_offer[view] = urllib.parse.urlunsplit(
                parts._replace(scheme="http"))
            extra = (f'<p><a href="{HTTP_LINK}">Essayer sans chiffrement '
                     "(HTTP)</a></p>")
        self.show_error(view, uri, "Impossible d'ouvrir cette page", detail,
                        extra)
        return True

    def on_tls_error(self, view, uri, _certificate, _errors):
        self.show_error(
            view, uri, "Certificat non valide",
            "La connexion n'est pas sûre : Brume a bloqué cette page.")
        return True


def main():
    GLib.set_prgname("brume")
    Browser().show_all()
    Gtk.main()


if __name__ == "__main__":
    main()
