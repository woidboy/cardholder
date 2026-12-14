# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import os
import sys
from gettext import gettext as _
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

try:
    from . import config
except ImportError:  # running from the source tree
    class config:  # type: ignore[no-redef]
        APP_ID = "io.github.woidboy.Cardholder"
        VERSION = "0.1.0-dev"
        PKGDATADIR = str(Path(__file__).resolve().parents[2] / "data")

from .db import Database  # noqa: E402
from .window import MainWindow  # noqa: E402


class Settings:
    """GSettings when the schema is installed, an in-memory fallback otherwise."""

    DEFAULTS = {"window-width": 420, "window-height": 760, "sort-order": "name"}

    def __init__(self, app_id: str):
        source = Gio.SettingsSchemaSource.get_default()
        self.gs = Gio.Settings.new(app_id) if source and source.lookup(app_id, True) else None
        self.mem = dict(self.DEFAULTS)

    def get(self, key):
        if self.gs is None:
            return self.mem[key]
        return self.gs.get_value(key).unpack()

    def set(self, key, value):
        if self.gs is None:
            self.mem[key] = value
        elif isinstance(value, int):
            self.gs.set_int(key, value)
        else:
            self.gs.set_string(key, value)


class CardholderApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=config.APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS,
                         resource_base_path="/" + config.APP_ID.replace(".", "/"))
        GLib.set_application_name(_("Cardholder"))
        self.db = None
        self.settings = None
        self.create_action("about", self.on_about)
        self.create_action("quit", lambda *_a: self.quit(), ["<Ctrl>q"])
        self.set_accels_for_action("window.close", ["<Ctrl>w"])

    def create_action(self, name, cb, accels=None):
        action = Gio.SimpleAction.new(name, None)
        action.connect("activate", cb)
        self.add_action(action)
        if accels:
            self.set_accels_for_action(f"app.{name}", accels)

    def do_startup(self):
        Adw.Application.do_startup(self)
        data_dir = os.environ.get("CARDHOLDER_DATA_DIR") or os.path.join(GLib.get_user_data_dir(), "cardholder")
        self.db = Database(data_dir)
        self.settings = Settings(config.APP_ID)
        css = Gtk.CssProvider()
        css_path = Path(config.PKGDATADIR) / "style.css"
        if css_path.exists():
            css.load_from_path(str(css_path))
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                      Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        icons = Path(config.PKGDATADIR) / "icons"
        if icons.is_dir():
            Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).add_search_path(str(icons))

    def do_activate(self):
        win = self.props.active_window
        if not win:
            win = MainWindow(self, self.db, self.settings)
        win.present()

    def do_shutdown(self):
        if self.db:
            self.db.close()
        Adw.Application.do_shutdown(self)

    def on_about(self, *_a):
        about = Adw.AboutDialog(
            application_name=_("Cardholder"),
            application_icon=config.APP_ID,
            developer_name="woidboy",
            version=config.VERSION,
            website="https://github.com/woidboy/cardholder",
            issue_url="https://github.com/woidboy/cardholder/issues",
            license_type=Gtk.License.GPL_3_0,
            comments=_("Keep your loyalty cards on your phone. A GTK port of Catima, "
                       "compatible with its backups."),
        )
        about.add_acknowledgement_section(_("Based on"), ["Catima https://catima.app"])
        about.add_legal_section("zxing-cpp", "© Axel Waggershauser and contributors",
                                Gtk.License.APACHE_2_0, None)
        about.present(self.props.active_window)


def main(version: str | None = None) -> int:
    app = CardholderApp()
    return app.run(sys.argv)
