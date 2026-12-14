# SPDX-License-Identifier: GPL-3.0-or-later
"""Read and write Catima backup files (.zip with catima.csv + card_<id>_<kind>.png).

Compatible with Catima's CSV format versions 1 and 2. Password-protected
backups (AES zip) need the optional `pyzipper` module.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from gettext import gettext as _

from .db import Database
from .models import Card, IMAGE_KINDS

try:
    import pyzipper
except ImportError:
    pyzipper = None

IMAGE_RE = re.compile(r"^card_(\d+)_(front|back|icon)\.png$")

CARD_HEADER = ["_id", "store", "note", "validfrom", "expiry", "balance", "balancetype", "cardid",
               "barcodeid", "barcodetype", "barcodeencoding", "headercolor", "starstatus",
               "lastused", "archive"]


class CatimaFormatError(Exception):
    pass


class PasswordRequired(Exception):
    pass


@dataclass
class ImportResult:
    imported: int = 0
    skipped_duplicates: int = 0
    groups: int = 0
    images: int = 0
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- export ----
def _fmt_balance(d: Decimal) -> str:
    # Java BigDecimal.toString() style for ordinary values
    s = format(d, "f")
    return s


def write_csv(db: Database) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow(["2"])
    out.write("\r\n")
    w.writerow(["_id"])
    for g in db.list_groups():
        w.writerow([g])
    out.write("\r\n")
    w.writerow(CARD_HEADER)
    cards = db.list_cards(archived=False) + db.list_cards(archived=True)
    cards.sort(key=lambda c: c.id)
    for c in cards:
        w.writerow([
            c.id, c.store, c.note,
            "" if c.valid_from is None else c.valid_from,
            "" if c.expiry is None else c.expiry,
            _fmt_balance(c.balance), c.balance_type or "", c.card_id, c.barcode_id or "",
            c.barcode_type or "", c.barcode_encoding or "ISO-8859-1",
            "" if c.header_color is None else c.header_color,
            c.star_status, c.last_used, c.archive_status,
        ])
    out.write("\r\n")
    w.writerow(["cardId", "groupId"])
    for card_id, group in sorted(db.all_card_groups()):
        w.writerow([card_id, group])
    return out.getvalue()


def export_zip(db: Database, path, password: str | None = None) -> int:
    """Write a Catima-compatible backup. Returns the number of cards written."""
    csv_bytes = write_csv(db).encode("utf-8")
    if password:
        if pyzipper is None:
            raise CatimaFormatError(_("Password protection needs the pyzipper module"))
        zf = pyzipper.AESZipFile(path, "w", compression=zipfile.ZIP_DEFLATED,
                                 encryption=pyzipper.WZ_AES)
        zf.setpassword(password.encode("utf-8"))
    else:
        zf = zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED)
    with zf:
        zf.writestr("catima.csv", csv_bytes)
        for p in sorted(db.image_dir.glob("card_*_*.png")):
            if IMAGE_RE.match(p.name):
                zf.write(p, p.name)
    return db.count_cards()


# ---------------------------------------------------------------- import ----
def _int_or_none(v: str | None) -> int | None:
    v = (v or "").strip()
    if not v:
        return None
    try:
        return int(v)
    except ValueError:
        return None


def _card_from_row(row: dict[str, str]) -> Card:
    store = (row.get("store") or "").strip()
    card_id = row.get("cardid") or ""
    if not store:
        raise CatimaFormatError(_("A card has no store name"))
    if not card_id:
        raise CatimaFormatError(_("Card “{store}” has no card ID").format(store=store))
    try:
        balance = Decimal((row.get("balance") or "0").strip() or "0")
    except InvalidOperation:
        balance = Decimal(0)
    return Card(
        id=_int_or_none(row.get("_id")),
        store=store,
        note=row.get("note") or "",
        valid_from=_int_or_none(row.get("validfrom")),
        expiry=_int_or_none(row.get("expiry")),
        balance=balance,
        balance_type=(row.get("balancetype") or "").strip() or None,
        card_id=card_id,
        barcode_id=row.get("barcodeid") or None,
        barcode_type=(row.get("barcodetype") or "").strip() or None,
        barcode_encoding=(row.get("barcodeencoding") or "").strip() or "ISO-8859-1",
        header_color=_int_or_none(row.get("headercolor")),
        star_status=1 if _int_or_none(row.get("starstatus")) == 1 else 0,
        last_used=_int_or_none(row.get("lastused")) or 0,
        archive_status=1 if _int_or_none(row.get("archive")) == 1 else 0,
    )


@dataclass
class ParsedBackup:
    cards: list[Card]
    groups: list[str]
    card_groups: list[tuple[int, str]]


def parse_csv(text: str) -> ParsedBackup:
    text = text.lstrip("﻿")
    first = text.split("\n", 1)[0].strip().strip('"')
    version = int(first) if first.isdigit() else 1
    if version == 1:
        reader = csv.DictReader(io.StringIO(text))
        return ParsedBackup([_card_from_row(r) for r in reader], [], [])
    if version != 2:
        raise CatimaFormatError(_("Unsupported Catima backup version {v}").format(v=version))

    # Sections are separated by blank lines; csv.reader yields [] for those,
    # and correctly keeps blank lines that sit inside quoted notes.
    sections: list[list[list[str]]] = [[]]
    for row in csv.reader(io.StringIO(text)):
        if not row:
            if sections[-1]:
                sections.append([])
            continue
        sections[-1].append(row)
    sections = [s for s in sections if s]
    if len(sections) < 3:
        raise CatimaFormatError(_("The backup is incomplete"))
    _version, groups_s, cards_s, *rest = sections
    groups = [r[0] for r in groups_s[1:] if r and r[0]]
    header = cards_s[0]
    cards = [_card_from_row(dict(zip(header, r))) for r in cards_s[1:]]
    card_groups = []
    if rest:
        for r in rest[0][1:]:
            if len(r) >= 2 and r[0].strip().isdigit():
                card_groups.append((int(r[0]), r[1]))
    return ParsedBackup(cards, groups, card_groups)


def _open_zip(path, password: str | None):
    zf = zipfile.ZipFile(path)
    encrypted = any(i.flag_bits & 0x1 for i in zf.infolist())
    if not encrypted:
        return zf
    zf.close()
    if pyzipper is None:
        raise CatimaFormatError(_("This backup is password protected, which needs the pyzipper module"))
    if not password:
        raise PasswordRequired()
    zf = pyzipper.AESZipFile(path)
    zf.setpassword(password.encode("utf-8"))
    return zf


def _same(a: Card, b: Card) -> bool:
    return (a.store, a.card_id, a.barcode_id, a.barcode_type) == (b.store, b.card_id, b.barcode_id, b.barcode_type)


def import_zip(db: Database, path, password: str | None = None) -> ImportResult:
    """Import a Catima .zip backup (or a bare catima.csv). Existing identical cards are skipped."""
    result = ImportResult()
    images: dict[tuple[int, str], bytes] = {}
    if zipfile.is_zipfile(path):
        try:
            with _open_zip(path, password) as zf:
                names = zf.namelist()
                csv_name = next((n for n in names if n.rsplit("/", 1)[-1] == "catima.csv"), None)
                if csv_name is None:
                    raise CatimaFormatError(_("No catima.csv found in the backup"))
                text = zf.read(csv_name).decode("utf-8")
                for n in names:
                    m = IMAGE_RE.match(n.rsplit("/", 1)[-1])
                    if m:
                        images[(int(m.group(1)), m.group(2))] = zf.read(n)
        except RuntimeError as e:  # wrong password
            if "password" in str(e).lower() or "Bad" in str(e):
                raise PasswordRequired() from e
            raise
    else:
        with open(path, encoding="utf-8") as f:
            text = f.read()

    parsed = parse_csv(text)
    existing = db.list_cards(archived=False) + db.list_cards(archived=True)

    for g in parsed.groups:
        if g not in db.list_groups():
            db.add_group(g)
            result.groups += 1

    id_map: dict[int, int] = {}
    for card in parsed.cards:
        old_id = card.id
        dup = next((e for e in existing if _same(e, card)), None)
        if dup is not None:
            result.skipped_duplicates += 1
            if old_id is not None:
                id_map[old_id] = dup.id
            continue
        card.id = None  # always allocate locally, avoids clobbering existing ids
        new_id = db.save_card(card)
        existing.append(card)
        result.imported += 1
        if old_id is not None:
            id_map[old_id] = new_id
            for kind in IMAGE_KINDS:
                data = images.get((old_id, kind))
                if data and db.get_image(new_id, kind) is None:
                    db.set_image(new_id, kind, data)
                    result.images += 1

    by_card: dict[int, set[str]] = {}
    for old_id, group in parsed.card_groups:
        if old_id in id_map:
            by_card.setdefault(id_map[old_id], set()).add(group)
    for cid, groups in by_card.items():
        db.set_card_groups(cid, sorted(set(db.get_card_groups(cid)) | groups))
    return result
