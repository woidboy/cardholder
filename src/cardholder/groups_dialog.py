# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

from gettext import gettext as _, ngettext

from gi.repository import Adw, Gtk


class GroupsDialog(Adw.Dialog):
    def __init__(self, win):
        super().__init__(title=_("Groups"), content_width=420, content_height=480)
        self.win = win
        self.db = win.db
        self.page = Adw.PreferencesPage()
        self.group = None
        tv = Adw.ToolbarView(content=self.page)
        tv.add_top_bar(Adw.HeaderBar())
        self.set_child(tv)
        self.connect("closed", lambda *_a: win.refresh())
        self._fill()

    def _fill(self):
        if self.group is not None:
            self.page.remove(self.group)
        self.group = Adw.PreferencesGroup(description=_("Groups appear as filters above the card list"))
        self.page.add(self.group)
        add_row = Adw.EntryRow(title=_("New Group"), show_apply_button=True)
        add_row.connect("apply", self._on_add)
        for name in self.db.list_groups():
            n = sum(1 for _c, g in self.db.all_card_groups() if g == name)
            row = Adw.EntryRow(title=ngettext("{n} card", "{n} cards", n).format(n=n),
                               text=name, show_apply_button=True)
            row.connect("apply", self._on_rename, name)
            delete = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER,
                                tooltip_text=_("Delete Group"))
            delete.add_css_class("flat")
            delete.connect("clicked", self._on_delete, name)
            row.add_suffix(delete)
            self.group.add(row)
        self.group.add(add_row)

    def _on_add(self, row):
        name = row.get_text().strip()
        if name:
            self.db.add_group(name)
            self._fill()

    def _on_rename(self, row, old):
        new = row.get_text().strip()
        if new and new != old and new not in self.db.list_groups():
            self.db.rename_group(old, new)
        self._fill()

    def _on_delete(self, _b, name):
        self.db.delete_group(name)
        self._fill()
