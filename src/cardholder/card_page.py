# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from gettext import gettext as _

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from .models import Card
from .widgets import CardFace, format_balance, format_date


class CardPage(Adw.NavigationPage):
    """Shows one card: big barcode first, details below."""

    def __init__(self, win, card: Card):
        super().__init__(title=card.store, tag=f"card-{card.id}")
        self.win = win
        self.db = win.db
        self.card = card
        self._inhibit = 0

        header = Adw.HeaderBar()
        menu = Gio.Menu()
        menu.append(_("_Edit"), "card.edit")
        menu.append(_("_Archive"), "card.archive")
        menu.append(_("_Delete"), "card.delete")
        self.menu_model = menu
        header.pack_end(Gtk.MenuButton(icon_name="view-more-symbolic", menu_model=menu,
                                       tooltip_text=_("Card Menu")))
        self.star = Gtk.ToggleButton(tooltip_text=_("Star"))
        self.star.connect("toggled", self._on_star)
        header.pack_end(self.star)

        actions = Gio.SimpleActionGroup()
        for name, cb in (("edit", lambda *_a: win.open_editor(self.card)),
                         ("archive", self._on_archive), ("delete", self._on_delete),
                         ("fullscreen", lambda *_a: self._open_fullscreen())):
            a = Gio.SimpleAction(name=name)
            a.connect("activate", cb)
            actions.add_action(a)
        self.insert_action_group("card", actions)

        self.face = CardFace()
        click = Gtk.GestureClick()
        click.connect("released", lambda *_a: self._open_fullscreen())
        self.face.add_controller(click)
        self.face.set_cursor(Gdk.Cursor.new_from_name("zoom-in"))
        self.face.set_tooltip_text(_("Show barcode fullscreen"))

        hint = Gtk.Label(label=_("Tap the card to enlarge the barcode"), wrap=True)
        hint.add_css_class("dim-label")
        hint.add_css_class("caption")

        self.details = Adw.PreferencesGroup()
        self.images_box = Gtk.Box(spacing=12, homogeneous=True)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18,
                      margin_top=12, margin_bottom=24, margin_start=12, margin_end=12)
        box.append(self.face)
        box.append(hint)
        box.append(self.details)
        box.append(self.images_box)
        scroll = Gtk.ScrolledWindow(child=Adw.Clamp(maximum_size=520, child=box),
                                    hscrollbar_policy=Gtk.PolicyType.NEVER)
        tv = Adw.ToolbarView(content=scroll)
        tv.add_top_bar(header)
        self.set_child(tv)

        self.connect("showing", self._on_showing)
        self.connect("hidden", self._on_hidden)
        self.db.touch(card.id)

    # ----------------------------------------------------------------------
    def _on_showing(self, *_a):
        card = self.db.get_card(self.card.id)
        if card is None:  # deleted from the editor
            GLib.idle_add(self.win.nav.pop_to_tag, "list")
            return
        self.card = card
        self._populate()
        # Keep the screen on while a barcode is shown at the till.
        app = self.win.get_application()
        if not self._inhibit:
            self._inhibit = app.inhibit(self.win, Gtk.ApplicationInhibitFlags.IDLE, _("Showing a barcode"))

    def _on_hidden(self, *_a):
        if self._inhibit:
            self.win.get_application().uninhibit(self._inhibit)
            self._inhibit = 0
        self.win.refresh()

    def _populate(self):
        card = self.card
        self.set_title(card.store)
        self.face.set_card(card)
        self.star.handler_block_by_func(self._on_star)
        self.star.set_active(card.starred)
        self.star.handler_unblock_by_func(self._on_star)
        self.star.set_icon_name("starred-symbolic" if card.starred else "non-starred-symbolic")
        self.menu_model.remove(1)
        self.menu_model.insert(1, _("_Unarchive") if card.archived else _("_Archive"), "card.archive")

        parent = self.details.get_parent()
        new = Adw.PreferencesGroup()
        parent.insert_child_after(new, self.details)
        parent.remove(self.details)
        self.details = new

        id_row = Adw.ActionRow(title=_("Card ID"), subtitle=GLib.markup_escape_text(card.card_id),
                               subtitle_selectable=True)
        id_row.add_css_class("property")
        copy = Gtk.Button(icon_name="edit-copy-symbolic", valign=Gtk.Align.CENTER,
                          tooltip_text=_("Copy"))
        copy.add_css_class("flat")
        copy.connect("clicked", self._copy_id)
        id_row.add_suffix(copy)
        new.add(id_row)

        if card.balance or card.balance_type:
            bal = Adw.ActionRow(title=_("Balance"), subtitle=format_balance(card))
            bal.add_css_class("property")
            upd = Gtk.Button(label=_("Update"), valign=Gtk.Align.CENTER)
            upd.add_css_class("flat")
            upd.connect("clicked", self._update_balance)
            bal.add_suffix(upd)
            new.add(bal)
        if card.valid_from is not None:
            r = Adw.ActionRow(title=_("Valid From"), subtitle=format_date(card.valid_from))
            r.add_css_class("property")
            new.add(r)
        if card.expiry is not None:
            r = Adw.ActionRow(title=_("Expiry Date"), subtitle=format_date(card.expiry))
            r.add_css_class("property")
            if card.is_expired():
                lbl = Gtk.Label(label=_("Expired"), valign=Gtk.Align.CENTER)
                lbl.add_css_class("error")
                lbl.add_css_class("heading")
                r.add_suffix(lbl)
            new.add(r)
        if card.note:
            r = Adw.ActionRow(title=_("Note"), subtitle=GLib.markup_escape_text(card.note),
                              subtitle_lines=0, subtitle_selectable=True)
            r.add_css_class("property")
            new.add(r)
        groups = self.db.get_card_groups(card.id)
        if groups:
            r = Adw.ActionRow(title=_("Groups"), subtitle=GLib.markup_escape_text(", ".join(groups)))
            r.add_css_class("property")
            new.add(r)

        while (c := self.images_box.get_first_child()) is not None:
            self.images_box.remove(c)
        for kind, label in (("front", _("Front")), ("back", _("Back"))):
            path = self.db.get_image(card.id, kind)
            if not path:
                continue
            pic = Gtk.Picture.new_for_filename(str(path))
            pic.set_content_fit(Gtk.ContentFit.COVER)
            pic.set_size_request(-1, 120)
            pic.add_css_class("card-image")
            pic.update_property([Gtk.AccessibleProperty.LABEL], [label])
            btn = Gtk.Button(child=pic, tooltip_text=label)
            btn.add_css_class("flat")
            btn.add_css_class("image-button-card")
            btn.connect("clicked", self._show_image, str(path), label)
            self.images_box.append(btn)
        self.images_box.set_visible(self.images_box.get_first_child() is not None)

    # ------------------------------------------------------------- actions --
    def _copy_id(self, *_a):
        self.get_clipboard().set(self.card.card_id)
        self.win.toast(_("Card ID copied"))

    def _on_star(self, button):
        self.db.set_starred(self.card.id, button.get_active())
        self.card.star_status = int(button.get_active())
        button.set_icon_name("starred-symbolic" if button.get_active() else "non-starred-symbolic")

    def _on_archive(self, *_a):
        archived = not self.card.archived
        self.db.set_archived(self.card.id, archived)
        self.win.toast(_("Card archived") if archived else _("Card restored"))
        self.win.nav.pop()

    def _on_delete(self, *_a):
        dlg = Adw.AlertDialog(heading=_("Delete Card?"),
                              body=_("“{store}” will be permanently deleted").format(store=self.card.store))
        dlg.add_response("cancel", _("_Cancel"))
        dlg.add_response("delete", _("_Delete"))
        dlg.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dlg.set_close_response("cancel")

        def resp(_d, r):
            if r == "delete":
                self.db.delete_card(self.card.id)
                self.win.toast(_("Card deleted"))
                self.win.nav.pop_to_tag("list")
        dlg.connect("response", resp)
        dlg.present(self.win)

    def _update_balance(self, *_a):
        dlg = Adw.AlertDialog(heading=_("Update Balance"), body=format_balance(self.card))
        entry = Gtk.Entry(input_purpose=Gtk.InputPurpose.NUMBER, activates_default=True,
                          placeholder_text=_("Amount"))
        dlg.set_extra_child(entry)
        dlg.add_response("cancel", _("_Cancel"))
        dlg.add_response("sub", _("_Subtract"))
        dlg.add_response("add", _("A_dd"))
        dlg.set_response_appearance("add", Adw.ResponseAppearance.SUGGESTED)
        dlg.set_default_response("add")
        dlg.set_close_response("cancel")

        def resp(_d, r):
            if r not in ("add", "sub"):
                return
            try:
                amount = Decimal(entry.get_text().replace(",", ".").strip())
            except InvalidOperation:
                self.win.toast(_("That's not a valid amount"))
                return
            self.card.balance += amount if r == "add" else -amount
            self.db.save_card(self.card)
            self._populate()
        dlg.connect("response", resp)
        dlg.present(self.win)

    def _open_fullscreen(self):
        self.win.nav.push(FullscreenBarcodePage(self.win, self.card))

    def _show_image(self, _b, path, label):
        pic = Gtk.Picture.new_for_filename(path)
        pic.set_content_fit(Gtk.ContentFit.CONTAIN)
        tv = Adw.ToolbarView(content=pic, extend_content_to_top_edge=False)
        tv.add_top_bar(Adw.HeaderBar())
        self.win.nav.push(Adw.NavigationPage(title=label, child=tv))


class FullscreenBarcodePage(Adw.NavigationPage):
    """Barcode only, as big as possible, window fullscreened. Tap to leave."""

    def __init__(self, win, card: Card):
        super().__init__(title=card.store)
        self.win = win
        face = CardFace(fullscreen=True)
        face.set_card(card)
        face.add_css_class("fullscreen-barcode")
        click = Gtk.GestureClick()
        click.connect("released", lambda *_a: win.nav.pop())
        face.add_controller(click)
        hb = Adw.HeaderBar()
        hb.add_css_class("flat")
        tv = Adw.ToolbarView(content=face)
        tv.add_top_bar(hb)
        tv.add_css_class("fullscreen-page")
        self.set_child(tv)
        self.connect("showing", lambda *_a: win.fullscreen())
        self.connect("hiding", lambda *_a: win.unfullscreen())
