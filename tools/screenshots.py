#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Render app screenshots at phone size. Dev tool, not installed.

usage: xvfb-run -a python3 tools/screenshots.py OUTDIR [--dark]
"""
import os
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
os.environ["CARDHOLDER_DATA_DIR"] = tempfile.mkdtemp()
os.environ.setdefault("GSK_RENDERER", "cairo")

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from cardholder import catima_io  # noqa: E402
from cardholder.main import CardholderApp  # noqa: E402

W, H = 360, int(os.environ.get("SHOT_HEIGHT", 720))
app = CardholderApp()
steps = []


def shot(name):
    def run(win):
        paintable = Gtk.WidgetPaintable.new(win)
        snap = Gtk.Snapshot()
        paintable.snapshot(snap, win.get_width(), win.get_height())
        node = snap.to_node()
        tex = win.get_renderer().render_texture(node, None)
        tex.save_to_png(str(out / f"{name}.png"))
        print("saved", name)
    return run


def on_activate(app):
    if "--dark" in sys.argv:
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
    win = app.props.active_window
    win.set_default_size(W, H)
    db = win.db
    z = Path(os.environ["CARDHOLDER_DATA_DIR"]) / "fixture.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.write(ROOT / "tests/data/catima_v2.csv", "catima.csv")
    seq = [
        shot("01-empty"),
        lambda w: (catima_io.import_zip(db, z), w.refresh()),
        shot("02-list"),
        lambda w: w.open_card(db.list_cards(query="Restaurant")[0].id),
        shot("03-card-linear"),
        lambda w: w.nav.pop(),
        lambda w: w.open_card(db.list_cards(query="Card 1")[0].id),
        shot("04-card-qr"),
        lambda w: w.nav.get_visible_page().activate_action("card.fullscreen", None),
        shot("05-fullscreen"),
        lambda w: w.nav.pop(),
        lambda w: w.open_editor(w.nav.get_visible_page().card),
        shot("06-edit"),
        lambda w: (w.nav.pop_to_tag("list"), w.lookup_action("show-archived").activate(None)),
        shot("07-archived-empty"),
        lambda w: (w.lookup_action("show-archived").activate(None), w.manage_groups()),
        shot("08-groups"),
    ]

    def step():
        if not seq:
            app.quit()
            return False
        try:
            seq.pop(0)(win)
        except Exception:  # report but continue
            import traceback
            traceback.print_exc()
        return True
    GLib.timeout_add(700, step)


app.connect("activate", lambda a: GLib.idle_add(lambda: on_activate(a) and False))
app.run([])
