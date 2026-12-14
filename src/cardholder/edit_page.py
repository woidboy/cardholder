# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import copy
from decimal import Decimal, InvalidOperation
from gettext import gettext as _

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from . import barcodes
from .models import IMAGE_KINDS, Card, rgb_to_argb_int
from .widgets import CardFace, format_date, load_image_as_png, scan_image_file

CURRENCIES = ["EUR", "USD", "GBP", "CHF", "SEK", "NOK", "DKK", "ISK", "PLN", "CZK", "HUF", "RON",
              "BGN", "TRY", "CAD", "AUD", "NZD", "JPY", "CNY", "INR", "BRL", "MXN", "ZAR", "KRW"]
ENCODINGS = ["ISO-8859-1", "UTF-8"]


class DateRow(Adw.ActionRow):
    """Row with a calendar popover and a clear button; value in epoch ms or None."""

    def __init__(self, title: str, value: int | None, on_change):
        super().__init__(title=title)
        self.value = value
        self.on_change = on_change
        self.calendar = Gtk.Calendar()
        self.calendar.connect("day-selected", self._picked)
        pop = Gtk.Popover(child=self.calendar)
        self.pick = Gtk.MenuButton(icon_name="x-office-calendar-symbolic", popover=pop,
                                   valign=Gtk.Align.CENTER, tooltip_text=_("Choose Date"))
        self.pick.add_css_class("flat")
        self.clear = Gtk.Button(icon_name="edit-clear-symbolic", valign=Gtk.Align.CENTER,
                                tooltip_text=_("Clear"))
        self.clear.add_css_class("flat")
        self.clear.connect("clicked", lambda *_a: self._set(None))
        self.add_suffix(self.clear)
        self.add_suffix(self.pick)
        self.set_activatable_widget(self.pick)
        self._set(value, notify=False)

    def _picked(self, cal):
        d = cal.get_date()
        local = GLib.DateTime.new_local(d.get_year(), d.get_month(), d.get_day_of_month(), 0, 0, 0)
        self._set(local.to_unix() * 1000)
        self.pick.popdown()

    def _set(self, value, notify=True):
        self.value = value
        self.set_subtitle(format_date(value) if value is not None else _("Not set"))
        self.clear.set_visible(value is not None)
        if value is not None:
            self.calendar.handler_block_by_func(self._picked)
            self.calendar.select_day(GLib.DateTime.new_from_unix_local(value // 1000))
            self.calendar.handler_unblock_by_func(self._picked)
        if notify:
            self.on_change()


class ImageRow(Adw.ActionRow):
    def __init__(self, title: str, page: "EditPage", kind: str, path):
        super().__init__(title=title)
        self.page, self.kind = page, kind
        self.data: bytes | None | str = "unchanged"
        self.has_image = path is not None
        self.thumb = Gtk.Picture(content_fit=Gtk.ContentFit.COVER, can_shrink=True)
        self.thumb.set_size_request(48, 32)
        self.thumb.add_css_class("thumb")
        if path:
            self.thumb.set_filename(str(path))
        self.add_prefix(self.thumb)
        choose = Gtk.Button(icon_name="document-open-symbolic", valign=Gtk.Align.CENTER,
                            tooltip_text=_("Choose Image"))
        choose.add_css_class("flat")
        choose.connect("clicked", self._choose)
        self.remove_btn = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER,
                                     tooltip_text=_("Remove Image"))
        self.remove_btn.add_css_class("flat")
        self.remove_btn.connect("clicked", self._remove)
        self.add_suffix(self.remove_btn)
        self.add_suffix(choose)
        self.set_activatable_widget(choose)
        self._update()

    def _update(self):
        self.remove_btn.set_visible(self.has_image)
        self.thumb.set_visible(self.has_image)
        self.set_subtitle("" if self.has_image else _("None"))

    def _choose(self, *_a):
        f = Gtk.FileFilter(name=_("Images"))
        f.add_pixbuf_formats()
        store = Gio.ListStore.new(Gtk.FileFilter)
        store.append(f)
        Gtk.FileDialog(title=self.get_title(), filters=store).open(self.page.win, None, self._chosen)

    def _chosen(self, dialog, result):
        try:
            path = dialog.open_finish(result).get_path()
            self.data = load_image_as_png(path)
        except GLib.Error as e:
            if not e.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                self.page.win.toast(_("Couldn't load the image"))
            return
        self.thumb.set_paintable(Gdk.Texture.new_from_bytes(GLib.Bytes.new(self.data)))
        self.has_image = True
        self._update()

    def _remove(self, *_a):
        self.data = None
        self.has_image = False
        self.thumb.set_paintable(None)
        self._update()


class EditPage(Adw.NavigationPage):
    def __init__(self, win, card: Card | None):
        self.is_new = card is None
        super().__init__(title=_("New Card") if self.is_new else _("Edit Card"))
        self.win = win
        self.db = win.db
        self.card = copy.deepcopy(card) if card else Card()

        cancel = Gtk.Button(label=_("_Cancel"), use_underline=True)
        cancel.connect("clicked", lambda *_a: win.nav.pop())
        self.save_btn = Gtk.Button(label=_("_Save"), use_underline=True)
        self.save_btn.add_css_class("suggested-action")
        self.save_btn.connect("clicked", self._save)
        header = Adw.HeaderBar(show_back_button=False, show_end_title_buttons=False,
                               show_start_title_buttons=False)
        header.pack_start(cancel)
        header.pack_end(self.save_btn)

        page = Adw.PreferencesPage()

        # --- preview
        self.preview = CardFace()
        pg = Adw.PreferencesGroup()
        pg.add(self.preview)
        page.add(pg)

        # --- card
        g = Adw.PreferencesGroup(title=_("Card"))
        self.store = Adw.EntryRow(title=_("Store Name"), text=self.card.store)
        self.store.connect("changed", self._changed)
        g.add(self.store)
        self.color = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=False),
                                           valign=Gtk.Align.CENTER)
        r, gg, b = self.card.color_rgb()
        rgba = Gdk.RGBA()
        rgba.red, rgba.green, rgba.blue, rgba.alpha = r, gg, b, 1.0
        self.color.set_rgba(rgba)
        self.color_set = self.card.header_color is not None
        self.color.connect("notify::rgba", self._on_color)
        color_row = Adw.ActionRow(title=_("Colour"))
        color_row.add_suffix(self.color)
        color_row.set_activatable_widget(self.color)
        g.add(color_row)
        page.add(g)

        # --- barcode
        g = Adw.PreferencesGroup(title=_("Barcode"))
        self.card_id = Adw.EntryRow(title=_("Card ID"), text=self.card.card_id)
        self.card_id.connect("changed", self._changed)
        scan_menu = Gio.Menu()
        scan_menu.append(_("Scan with _Camera"), "edit.scan-camera")
        scan_menu.append(_("Scan from _Image…"), "edit.scan-image")
        scan = Gtk.MenuButton(icon_name="camera-photo-symbolic", menu_model=scan_menu,
                              valign=Gtk.Align.CENTER, tooltip_text=_("Scan Barcode"))
        scan.add_css_class("flat")
        self.card_id.add_suffix(scan)
        g.add(self.card_id)

        self.types = [None, *barcodes.CATIMA_NAMES]
        self.type_row = Adw.ComboRow(title=_("Barcode Type"),
                                     model=Gtk.StringList.new([barcodes.label(t) for t in self.types]))
        self.type_row.set_selected(self.types.index(self.card.barcode_type)
                                   if self.card.barcode_type in self.types else 0)
        self.type_row.connect("notify::selected", self._changed)
        g.add(self.type_row)

        self.barcode_id = Adw.EntryRow(title=_("Barcode Value (if different from Card ID)"),
                                       text=self.card.barcode_id or "")
        self.barcode_id.connect("changed", self._changed)
        g.add(self.barcode_id)

        enc = self.card.barcode_encoding if self.card.barcode_encoding in ENCODINGS else ENCODINGS[0]
        self.encoding_row = Adw.ComboRow(title=_("Text Encoding"), model=Gtk.StringList.new(ENCODINGS),
                                         subtitle=_("Only matters for non-ASCII text"))
        self.encoding_row.set_selected(ENCODINGS.index(enc))
        self.encoding_row.connect("notify::selected", self._changed)
        g.add(self.encoding_row)
        page.add(g)

        # --- details
        g = Adw.PreferencesGroup(title=_("Details"))
        self.balance = Adw.EntryRow(title=_("Balance"), input_purpose=Gtk.InputPurpose.NUMBER,
                                    text="" if not self.card.balance else format(self.card.balance, "f"))
        self.balance.connect("changed", self._changed)
        g.add(self.balance)
        self.currencies = [None, *CURRENCIES]
        if self.card.balance_type and self.card.balance_type not in self.currencies:
            self.currencies.append(self.card.balance_type)
        self.currency_row = Adw.ComboRow(
            title=_("Balance Type"),
            model=Gtk.StringList.new([_("Points")] + self.currencies[1:]))
        self.currency_row.set_selected(self.currencies.index(self.card.balance_type))
        g.add(self.currency_row)
        self.valid_from = DateRow(_("Valid From"), self.card.valid_from, self._changed)
        self.expiry = DateRow(_("Expiry Date"), self.card.expiry, self._changed)
        g.add(self.valid_from)
        g.add(self.expiry)
        page.add(g)

        g = Adw.PreferencesGroup(title=_("Note"))
        self.note = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False,
                                 top_margin=10, bottom_margin=10, left_margin=12, right_margin=12)
        self.note.get_buffer().set_text(self.card.note)
        self.note.add_css_class("card")
        self.note.add_css_class("note-view")
        self.note.set_size_request(-1, 90)
        g.add(self.note)
        page.add(g)

        # --- groups
        self.groups_group = Adw.PreferencesGroup(title=_("Groups"))
        self.group_checks: dict[str, Gtk.CheckButton] = {}
        selected = set(self.db.get_card_groups(self.card.id)) if self.card.id else set()
        for name in self.db.list_groups():
            self._add_group_row(name, name in selected)
        self.new_group = Adw.EntryRow(title=_("New Group"), show_apply_button=True)
        self.new_group.connect("apply", self._on_new_group)
        self.groups_group.add(self.new_group)
        page.add(self.groups_group)

        # --- images
        g = Adw.PreferencesGroup(title=_("Images"))
        self.image_rows = {}
        for kind, title in zip(IMAGE_KINDS, (_("Front"), _("Back"), _("List Icon"))):
            row = ImageRow(title, self, kind, self.db.get_image(self.card.id, kind) if self.card.id else None)
            self.image_rows[kind] = row
            g.add(row)
        page.add(g)

        tv = Adw.ToolbarView(content=page)
        tv.add_top_bar(header)
        self.set_child(tv)

        actions = Gio.SimpleActionGroup()
        for name, cb in (("scan-camera", self._scan_camera), ("scan-image", self._scan_image)):
            a = Gio.SimpleAction(name=name)
            a.connect("activate", cb)
            actions.add_action(a)
        self.insert_action_group("edit", actions)
        a = actions.lookup_action("scan-camera")
        from .scanner import camera_supported
        a.set_enabled(camera_supported())

        self._changed()
        if self.is_new:
            self.connect("shown", lambda *_a: self.store.grab_focus())

    # ---------------------------------------------------------------------
    def _add_group_row(self, name: str, active: bool):
        check = Gtk.CheckButton(active=active, valign=Gtk.Align.CENTER)
        row = Adw.ActionRow(title=GLib.markup_escape_text(name))
        row.add_prefix(check)
        row.set_activatable_widget(check)
        self.group_checks[name] = check
        if hasattr(self, "new_group"):
            self.groups_group.remove(self.new_group)
            self.groups_group.add(row)
            self.groups_group.add(self.new_group)
        else:
            self.groups_group.add(row)

    def _on_new_group(self, entry):
        name = entry.get_text().strip()
        if not name:
            return
        if name in self.group_checks:
            self.group_checks[name].set_active(True)
        else:
            self._add_group_row(name, True)
        entry.set_text("")

    def _on_color(self, *_a):
        self.color_set = True
        self._changed()

    def _collect(self) -> Card:
        c = self.card
        c.store = self.store.get_text().strip()
        c.card_id = self.card_id.get_text().strip()
        c.barcode_id = self.barcode_id.get_text().strip() or None
        c.barcode_type = self.types[self.type_row.get_selected()]
        c.barcode_encoding = ENCODINGS[self.encoding_row.get_selected()]
        if self.color_set:
            rgba = self.color.get_rgba()
            c.header_color = rgb_to_argb_int(rgba.red, rgba.green, rgba.blue)
        try:
            txt = self.balance.get_text().replace(",", ".").strip()
            c.balance = Decimal(txt) if txt else Decimal(0)
        except InvalidOperation:
            pass
        c.balance_type = self.currencies[self.currency_row.get_selected()]
        c.valid_from = self.valid_from.value
        c.expiry = self.expiry.value
        buf = self.note.get_buffer()
        c.note = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
        return c

    def _changed(self, *_a):
        c = self._collect()
        preview = copy.copy(c)
        if not preview.store:
            preview.store = _("Store Name")
        self.preview.set_card(preview)
        bal_ok = True
        try:
            txt = self.balance.get_text().replace(",", ".").strip()
            Decimal(txt) if txt else None
        except InvalidOperation:
            bal_ok = False
        (self.balance.remove_css_class if bal_ok else self.balance.add_css_class)("error")
        self.encoding_row.set_visible(barcodes.is_2d(c.barcode_type) or c.barcode_type == "PDF_417")
        self.save_btn.set_sensitive(bool(c.store and c.card_id and bal_ok and not self.preview.error))

    def _save(self, *_a):
        c = self._collect()
        card_id = self.db.save_card(c)
        self.db.set_card_groups(card_id, [n for n, chk in self.group_checks.items() if chk.get_active()])
        for kind, row in self.image_rows.items():
            if row.data != "unchanged":
                self.db.set_image(card_id, kind, row.data)
        nav = self.win.nav
        if self.is_new:
            nav.pop()
            self.win.open_card(card_id)
        else:
            nav.pop()

    # ------------------------------------------------------------ scanning --
    def apply_scan(self, result: barcodes.ScanResult):
        self.card_id.set_text(result.text)
        self.barcode_id.set_text("")
        if result.catima_name in self.types:
            self.type_row.set_selected(self.types.index(result.catima_name))
        self.win.toast(_("Found {type} barcode").format(type=barcodes.label(result.catima_name)))

    def _scan_camera(self, *_a):
        from .scanner import ScannerPage
        self.win.nav.push(ScannerPage(self.win, self.apply_scan))

    def _scan_image(self, *_a):
        f = Gtk.FileFilter(name=_("Images"))
        f.add_pixbuf_formats()
        store = Gio.ListStore.new(Gtk.FileFilter)
        store.append(f)

        def chosen(d, res):
            try:
                path = d.open_finish(res).get_path()
                results = scan_image_file(path)
            except GLib.Error as e:
                if not e.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                    self.win.toast(_("Couldn't load the image"))
                return
            if results:
                self.apply_scan(results[0])
            else:
                self.win.toast(_("No barcode found in the image"))
        Gtk.FileDialog(title=_("Scan from Image"), filters=store).open(self.win, None, chosen)
