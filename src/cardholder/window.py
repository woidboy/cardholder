# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import datetime
from gettext import gettext as _, ngettext

from gi.repository import Adw, Gio, GLib, GObject, Gtk

from . import catima_io
from .db import Database
from .models import Card
from .widgets import CardBadge, format_balance, format_date


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app, db: Database, settings):
        super().__init__(application=app, title=_("Cardholder"))
        self.db = db
        self.settings = settings
        self.set_default_size(settings.get("window-width"), settings.get("window-height"))
        self.set_size_request(360, 294)
        self.connect("close-request", self._on_close)
        self.current_group: str | None = None

        self.toasts = Adw.ToastOverlay()
        self.nav = Adw.NavigationView()
        self.toasts.set_child(self.nav)
        self.set_content(self.toasts)
        self.nav.add(self._build_list_page())

        self._add_actions()
        self.refresh()

    # ------------------------------------------------------------- building --
    def _build_list_page(self) -> Adw.NavigationPage:
        self.title_widget = Adw.WindowTitle(title=_("Cardholder"))
        header = Adw.HeaderBar(title_widget=self.title_widget)

        add = Gtk.Button(icon_name="list-add-symbolic", tooltip_text=_("Add Card"),
                         action_name="win.add-card")
        header.pack_start(add)

        menu = Gio.Menu()
        view = Gio.Menu()
        view.append(_("Show _Archived Cards"), "win.show-archived")
        sort = Gio.Menu()
        sort.append(_("_Name"), "win.sort::name")
        sort.append(_("_Recently Used"), "win.sort::last-used")
        sort.append(_("_Expiry Date"), "win.sort::expiry")
        view.append_submenu(_("_Sort By"), sort)
        menu.append_section(None, view)
        data = Gio.Menu()
        data.append(_("_Manage Groups"), "win.manage-groups")
        data.append(_("_Import Backup…"), "win.import")
        data.append(_("E_xport Backup…"), "win.export")
        menu.append_section(None, data)
        about = Gio.Menu()
        about.append(_("_About Cardholder"), "app.about")
        menu.append_section(None, about)
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu,
                                       tooltip_text=_("Main Menu"), primary=True))

        self.search_button = Gtk.ToggleButton(icon_name="system-search-symbolic",
                                              tooltip_text=_("Search"))
        header.pack_end(self.search_button)

        self.search_entry = Gtk.SearchEntry(placeholder_text=_("Search cards"), hexpand=True)
        self.search_entry.connect("search-changed", lambda *_a: self.refresh())
        clamp = Adw.Clamp(maximum_size=600, child=self.search_entry)
        self.search_bar = Gtk.SearchBar(child=clamp, key_capture_widget=self)
        self.search_bar.connect_entry(self.search_entry)
        self.search_button.bind_property("active", self.search_bar, "search-mode-enabled",
                                         GObject.BindingFlags.BIDIRECTIONAL)

        # group "chips"
        self.groups_box = Gtk.Box(spacing=6, margin_start=12, margin_end=12, margin_top=6, margin_bottom=6)
        groups_scroll = Gtk.ScrolledWindow(child=self.groups_box, vscrollbar_policy=Gtk.PolicyType.NEVER)
        groups_scroll.add_css_class("group-chips")
        self.groups_revealer = Gtk.Revealer(child=groups_scroll)

        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.listbox.add_css_class("boxed-list")
        self.listbox.connect("row-activated", self._on_row_activated)
        list_clamp = Adw.Clamp(maximum_size=600, child=self.listbox,
                               margin_top=12, margin_bottom=24, margin_start=12, margin_end=12)
        list_scroll = Gtk.ScrolledWindow(child=list_clamp, vexpand=True,
                                         hscrollbar_policy=Gtk.PolicyType.NEVER)

        empty_btns = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, halign=Gtk.Align.CENTER)
        b1 = Gtk.Button(label=_("_Add Card"), use_underline=True, action_name="win.add-card")
        b1.add_css_class("pill")
        b1.add_css_class("suggested-action")
        b2 = Gtk.Button(label=_("_Import Catima Backup"), use_underline=True, action_name="win.import")
        b2.add_css_class("pill")
        empty_btns.append(b1)
        empty_btns.append(b2)
        self.empty_page = Adw.StatusPage(
            icon_name="cardholder-wallet-symbolic", title=_("No Cards Yet"),
            description=_("Add your loyalty cards, or import a backup from Catima on Android"),
            child=empty_btns)
        self.no_results = Adw.StatusPage(icon_name="system-search-symbolic", title=_("No Results"))

        self.stack = Gtk.Stack()
        self.stack.add_named(list_scroll, "list")
        self.stack.add_named(self.empty_page, "empty")
        self.stack.add_named(self.no_results, "no-results")

        tv = Adw.ToolbarView(content=self.stack)
        tv.add_top_bar(header)
        tv.add_top_bar(self.search_bar)
        tv.add_top_bar(self.groups_revealer)
        return Adw.NavigationPage(title=_("Cards"), child=tv, tag="list")

    def _add_actions(self):
        def simple(name, cb, accel=None):
            a = Gio.SimpleAction(name=name)
            a.connect("activate", cb)
            self.add_action(a)
            if accel:
                self.get_application().set_accels_for_action(f"win.{name}", [accel])

        simple("add-card", lambda *_a: self.open_editor(None), "<Ctrl>n")
        simple("import", lambda *_a: self.import_backup(), "<Ctrl>o")
        simple("export", lambda *_a: self.export_backup(), "<Ctrl>s")
        simple("manage-groups", lambda *_a: self.manage_groups())
        simple("search", lambda *_a: self.search_button.set_active(True), "<Ctrl>f")

        archived = Gio.SimpleAction.new_stateful("show-archived", None, GLib.Variant.new_boolean(False))
        archived.connect("change-state", self._on_show_archived)
        self.add_action(archived)
        sort = Gio.SimpleAction.new_stateful("sort", GLib.VariantType.new("s"),
                                             GLib.Variant.new_string(self.settings.get("sort-order")))
        sort.connect("change-state", self._on_sort)
        self.add_action(sort)

    # ---------------------------------------------------------------- state --
    def _on_close(self, *_a):
        if not self.is_maximized():
            w, h = self.get_default_size()
            self.settings.set("window-width", w)
            self.settings.set("window-height", h)
        return False

    def _on_show_archived(self, action, value):
        action.set_state(value)
        self.refresh()

    def _on_sort(self, action, value):
        action.set_state(value)
        self.settings.set("sort-order", value.get_string())
        self.refresh()

    @property
    def show_archived(self) -> bool:
        return self.lookup_action("show-archived").get_state().get_boolean()

    def toast(self, text: str):
        self.toasts.add_toast(Adw.Toast(title=text))

    # ---------------------------------------------------------------- list ---
    def refresh(self):
        self._refresh_groups()
        archived = self.show_archived
        self.title_widget.set_title(_("Archived") if archived else _("Cardholder"))
        query = self.search_entry.get_text().strip()
        cards = self.db.list_cards(query=query, group=self.current_group, archived=archived,
                                   sort=self.settings.get("sort-order"))
        while (row := self.listbox.get_row_at_index(0)) is not None:
            self.listbox.remove(row)
        for card in cards:
            self.listbox.append(self._make_row(card))

        if cards:
            self.stack.set_visible_child_name("list")
        elif not query and self.current_group is None and not archived and self.db.count_cards() == 0:
            self.stack.set_visible_child_name("empty")
        else:
            self.no_results.set_description(
                _("No archived cards") if archived and not query else _("Try a different search or group"))
            self.stack.set_visible_child_name("no-results")
        count = len(cards)
        self.title_widget.set_subtitle(ngettext("{n} card", "{n} cards", count).format(n=count) if count else "")

    def _make_row(self, card: Card) -> Gtk.ListBoxRow:
        parts = []
        if card.balance or card.balance_type:
            parts.append(format_balance(card))
        if card.expiry is not None:
            parts.append((_("Expired {date}") if card.is_expired() else _("Expires {date}"))
                         .format(date=format_date(card.expiry)))
        if not parts and card.note:
            parts.append(card.note.splitlines()[0])
        row = Adw.ActionRow(title=GLib.markup_escape_text(card.store),
                            subtitle=GLib.markup_escape_text(" · ".join(parts)),
                            activatable=True, subtitle_lines=1)
        row.add_prefix(CardBadge(card, self.db.get_image(card.id, "icon")))
        if card.starred:
            star = Gtk.Image(icon_name="starred-symbolic", tooltip_text=_("Starred"))
            star.add_css_class("star")
            row.add_suffix(star)
        if card.is_expired():
            row.add_css_class("expired")
        row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        row.card_id = card.id
        return row

    def _refresh_groups(self):
        groups = self.db.list_groups()
        if self.current_group not in groups:
            self.current_group = None
        while (c := self.groups_box.get_first_child()) is not None:
            self.groups_box.remove(c)
        if not groups:
            self.groups_revealer.set_reveal_child(False)
            return
        first = None
        for name in [None, *groups]:
            b = Gtk.ToggleButton(label=_("All") if name is None else name)
            b.add_css_class("pill-chip")
            if first is None:
                first = b
            else:
                b.set_group(first)
            b.set_active(name == self.current_group)
            b.connect("toggled", self._on_group_toggled, name)
            self.groups_box.append(b)
        self.groups_revealer.set_reveal_child(True)

    def _on_group_toggled(self, button, name):
        if button.get_active() and self.current_group != name:
            self.current_group = name
            GLib.idle_add(self.refresh)

    def _on_row_activated(self, _lb, row):
        self.open_card(row.card_id)

    # ----------------------------------------------------------- navigation --
    def open_card(self, card_id: int):
        from .card_page import CardPage
        card = self.db.get_card(card_id)
        if card:
            self.nav.push(CardPage(self, card))

    def open_editor(self, card: Card | None):
        from .edit_page import EditPage
        self.nav.push(EditPage(self, card))

    # ------------------------------------------------------- import/export --
    def _zip_filter(self) -> Gio.ListStore:
        f = Gtk.FileFilter(name=_("Catima backups"))
        f.add_suffix("zip")
        f.add_suffix("csv")
        f.add_mime_type("application/zip")
        store = Gio.ListStore.new(Gtk.FileFilter)
        store.append(f)
        return store

    def import_backup(self):
        dialog = Gtk.FileDialog(title=_("Import Catima Backup"), filters=self._zip_filter())
        dialog.open(self, None, self._on_import_chosen)

    def _on_import_chosen(self, dialog, result):
        try:
            gfile = dialog.open_finish(result)
        except GLib.Error:
            return
        self._do_import(gfile.get_path(), None)

    def _do_import(self, path, password):
        try:
            res = catima_io.import_zip(self.db, path, password)
        except catima_io.PasswordRequired:
            self.ask_password(_("Password Protected Backup"),
                              _("Enter the password used when exporting this backup"),
                              _("_Import"), lambda pw: self._do_import(path, pw), retry=password is not None)
            return
        except (catima_io.CatimaFormatError, OSError, UnicodeDecodeError, ValueError) as e:
            self.error_dialog(_("Import Failed"), str(e))
            return
        self.refresh()
        msg = ngettext("Imported {n} card", "Imported {n} cards", res.imported).format(n=res.imported)
        if res.skipped_duplicates:
            msg += " · " + ngettext("{n} already present", "{n} already present",
                                    res.skipped_duplicates).format(n=res.skipped_duplicates)
        self.toast(msg)

    def export_backup(self):
        if self.db.count_cards() == 0:
            self.toast(_("There are no cards to export"))
            return
        self.ask_password(
            _("Export Backup"),
            _("The backup can be imported in Cardholder and in Catima on Android. "
              "Optionally protect it with a password."),
            _("_Export"), self._choose_export_file, optional=True)

    def _choose_export_file(self, password):
        name = f"catima_backup_{datetime.date.today().isoformat()}.zip"
        dialog = Gtk.FileDialog(title=_("Export Backup"), initial_name=name, filters=self._zip_filter())

        def done(d, result):
            try:
                gfile = d.save_finish(result)
            except GLib.Error:
                return
            try:
                n = catima_io.export_zip(self.db, gfile.get_path(), password or None)
            except (catima_io.CatimaFormatError, OSError) as e:
                self.error_dialog(_("Export Failed"), str(e))
                return
            self.toast(ngettext("Exported {n} card", "Exported {n} cards", n).format(n=n))
        dialog.save(self, None, done)

    # -------------------------------------------------------------- dialogs --
    def ask_password(self, heading, body, confirm_label, callback, optional=False, retry=False):
        dlg = Adw.AlertDialog(heading=heading, body=body)
        entry = Gtk.PasswordEntry(show_peek_icon=True, activates_default=True,
                                  placeholder_text=_("Password (optional)") if optional else _("Password"))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.append(entry)
        if retry:
            err = Gtk.Label(label=_("Wrong password, please try again"), xalign=0)
            err.add_css_class("error")
            box.append(err)
        dlg.set_extra_child(box)
        dlg.add_response("cancel", _("_Cancel"))
        dlg.add_response("ok", confirm_label)
        dlg.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
        dlg.set_default_response("ok")
        dlg.set_close_response("cancel")
        if not optional:
            dlg.set_response_enabled("ok", False)
            entry.connect("changed", lambda e: dlg.set_response_enabled("ok", bool(e.get_text())))

        def on_response(_d, response):
            if response == "ok":
                callback(entry.get_text())
        dlg.connect("response", on_response)
        dlg.present(self)
        entry.grab_focus()

    def error_dialog(self, heading, body):
        dlg = Adw.AlertDialog(heading=heading, body=body)
        dlg.add_response("close", _("_Close"))
        dlg.present(self)

    def manage_groups(self):
        from .groups_dialog import GroupsDialog
        GroupsDialog(self).present(self)

