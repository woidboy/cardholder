# SPDX-License-Identifier: GPL-3.0-or-later
"""SQLite storage. Table and column names mirror Catima's DBHelper."""

from __future__ import annotations

import os
import sqlite3
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .models import IMAGE_KINDS, Card

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS cards (
    _id INTEGER PRIMARY KEY AUTOINCREMENT,
    store TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    validfrom INTEGER,
    expiry INTEGER,
    balance TEXT NOT NULL DEFAULT '0',
    balancetype TEXT,
    cardid TEXT NOT NULL,
    barcodeid TEXT,
    barcodetype TEXT,
    barcodeencoding TEXT,
    headercolor INTEGER,
    starstatus INTEGER NOT NULL DEFAULT 0,
    lastused INTEGER NOT NULL DEFAULT 0,
    zoomlevel INTEGER NOT NULL DEFAULT 100,
    zoomlevelwidth INTEGER NOT NULL DEFAULT 100,
    archive INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS groups (
    _id TEXT PRIMARY KEY,
    orderId INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS cardsGroups (
    cardId INTEGER NOT NULL REFERENCES cards(_id) ON DELETE CASCADE,
    groupId TEXT NOT NULL REFERENCES groups(_id) ON DELETE CASCADE ON UPDATE CASCADE,
    PRIMARY KEY (cardId, groupId)
);
"""

SORT_ORDERS = {
    "name": "lower(store) ASC",
    "last-used": "lastused DESC, lower(store) ASC",
    "expiry": "expiry IS NULL, expiry ASC, lower(store) ASC",
}


def _row_to_card(r: sqlite3.Row) -> Card:
    try:
        balance = Decimal(r["balance"] or "0")
    except InvalidOperation:
        balance = Decimal(0)
    return Card(
        id=r["_id"], store=r["store"], note=r["note"] or "",
        valid_from=r["validfrom"], expiry=r["expiry"], balance=balance,
        balance_type=r["balancetype"] or None, card_id=r["cardid"],
        barcode_id=r["barcodeid"] or None, barcode_type=r["barcodetype"] or None,
        barcode_encoding=r["barcodeencoding"] or "ISO-8859-1",
        header_color=r["headercolor"], star_status=r["starstatus"],
        last_used=r["lastused"], archive_status=r["archive"],
        zoom_level=r["zoomlevel"], zoom_level_width=r["zoomlevelwidth"],
    )


def _card_values(c: Card) -> tuple:
    return (c.store, c.note, c.valid_from, c.expiry, str(c.balance), c.balance_type,
            c.card_id, c.barcode_id, c.barcode_type, c.barcode_encoding, c.header_color,
            c.star_status, c.last_used, c.zoom_level, c.zoom_level_width, c.archive_status)


_COLS = ("store, note, validfrom, expiry, balance, balancetype, cardid, barcodeid, barcodetype, "
         "barcodeencoding, headercolor, starstatus, lastused, zoomlevel, zoomlevelwidth, archive")


class Database:
    def __init__(self, data_dir: str | os.PathLike):
        self.data_dir = Path(data_dir)
        self.image_dir = self.data_dir / "images"
        self.image_dir.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.data_dir / "cardholder.db")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        self.conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        self.conn.commit()

    def close(self):
        self.conn.close()

    # ---- cards -------------------------------------------------------------
    def list_cards(self, query: str = "", group: str | None = None,
                   archived: bool = False, sort: str = "name") -> list[Card]:
        sql = "SELECT cards.* FROM cards"
        args: list = []
        where = ["archive = ?"]
        args.append(1 if archived else 0)
        if group is not None:
            sql += " JOIN cardsGroups ON cardsGroups.cardId = cards._id"
            where.append("cardsGroups.groupId = ?")
            args.append(group)
        if query:
            where.append("(store LIKE ? ESCAPE '\\' OR note LIKE ? ESCAPE '\\' OR cardid LIKE ? ESCAPE '\\')")
            q = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            args += [q, q, q]
        sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY starstatus DESC, " + SORT_ORDERS.get(sort, SORT_ORDERS["name"])
        return [_row_to_card(r) for r in self.conn.execute(sql, args)]

    def count_cards(self, archived: bool | None = None) -> int:
        if archived is None:
            return self.conn.execute("SELECT count(*) FROM cards").fetchone()[0]
        return self.conn.execute("SELECT count(*) FROM cards WHERE archive = ?",
                                 (1 if archived else 0,)).fetchone()[0]

    def get_card(self, card_id: int) -> Card | None:
        r = self.conn.execute("SELECT * FROM cards WHERE _id = ?", (card_id,)).fetchone()
        return _row_to_card(r) if r else None

    def save_card(self, card: Card) -> int:
        if card.id is None:
            cur = self.conn.execute(
                f"INSERT INTO cards ({_COLS}) VALUES ({','.join('?' * 16)})", _card_values(card))
            card.id = cur.lastrowid
        else:
            sets = ", ".join(f"{c.strip()} = ?" for c in _COLS.split(","))
            self.conn.execute(f"UPDATE cards SET {sets} WHERE _id = ?", (*_card_values(card), card.id))
        self.conn.commit()
        return card.id

    def insert_card_with_id(self, card: Card) -> int:
        """Used by import: keep the id if it is free, else allocate a new one."""
        if card.id is not None and self.get_card(card.id) is None:
            self.conn.execute(f"INSERT INTO cards (_id, {_COLS}) VALUES (?, {','.join('?' * 16)})",
                              (card.id, *_card_values(card)))
            self.conn.commit()
            return card.id
        card.id = None
        return self.save_card(card)

    def delete_card(self, card_id: int):
        self.conn.execute("DELETE FROM cards WHERE _id = ?", (card_id,))
        self.conn.commit()
        for kind in IMAGE_KINDS:
            p = self.image_path(card_id, kind)
            if p.exists():
                p.unlink()

    def set_starred(self, card_id: int, starred: bool):
        self.conn.execute("UPDATE cards SET starstatus = ? WHERE _id = ?", (int(starred), card_id))
        self.conn.commit()

    def set_archived(self, card_id: int, archived: bool):
        self.conn.execute("UPDATE cards SET archive = ? WHERE _id = ?", (int(archived), card_id))
        self.conn.commit()

    def touch(self, card_id: int):
        self.conn.execute("UPDATE cards SET lastused = ? WHERE _id = ?", (int(time.time()), card_id))
        self.conn.commit()

    # ---- images ------------------------------------------------------------
    def image_path(self, card_id: int, kind: str) -> Path:
        assert kind in IMAGE_KINDS
        return self.image_dir / f"card_{card_id}_{kind}.png"

    def get_image(self, card_id: int, kind: str) -> Path | None:
        p = self.image_path(card_id, kind)
        return p if p.exists() else None

    def set_image(self, card_id: int, kind: str, png_bytes: bytes | None):
        p = self.image_path(card_id, kind)
        if png_bytes is None:
            if p.exists():
                p.unlink()
            return
        tmp = p.with_suffix(".tmp")
        tmp.write_bytes(png_bytes)
        tmp.replace(p)

    # ---- groups ------------------------------------------------------------
    def list_groups(self) -> list[str]:
        return [r[0] for r in self.conn.execute("SELECT _id FROM groups ORDER BY orderId, lower(_id)")]

    def add_group(self, name: str):
        name = name.strip()
        if not name:
            return
        n = self.conn.execute("SELECT coalesce(max(orderId), -1) + 1 FROM groups").fetchone()[0]
        self.conn.execute("INSERT OR IGNORE INTO groups (_id, orderId) VALUES (?, ?)", (name, n))
        self.conn.commit()

    def rename_group(self, old: str, new: str):
        self.conn.execute("UPDATE groups SET _id = ? WHERE _id = ?", (new.strip(), old))
        self.conn.commit()

    def delete_group(self, name: str):
        self.conn.execute("DELETE FROM groups WHERE _id = ?", (name,))
        self.conn.commit()

    def get_card_groups(self, card_id: int) -> list[str]:
        return [r[0] for r in self.conn.execute(
            "SELECT groupId FROM cardsGroups JOIN groups ON groups._id = groupId "
            "WHERE cardId = ? ORDER BY orderId", (card_id,))]

    def set_card_groups(self, card_id: int, groups: list[str]):
        self.conn.execute("DELETE FROM cardsGroups WHERE cardId = ?", (card_id,))
        for g in groups:
            self.add_group(g)
            self.conn.execute("INSERT OR IGNORE INTO cardsGroups (cardId, groupId) VALUES (?, ?)",
                              (card_id, g))
        self.conn.commit()

    def all_card_groups(self) -> list[tuple[int, str]]:
        return [(r[0], r[1]) for r in self.conn.execute("SELECT cardId, groupId FROM cardsGroups")]
