# SPDX-License-Identifier: GPL-3.0-or-later
import sys
import zipfile
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cardholder import barcodes, catima_io  # noqa: E402
from cardholder.db import Database  # noqa: E402
from cardholder.models import Card, rgb_to_argb_int  # noqa: E402

DATA = Path(__file__).parent / "data"


@pytest.fixture
def db(tmp_path):
    d = Database(tmp_path / "data")
    yield d
    d.close()


def test_parse_catima_v2_fixture():
    parsed = catima_io.parse_csv((DATA / "catima_v2.csv").read_text("utf-8"))
    assert parsed.groups == ["Health", "Food", "Fashion"]
    assert len(parsed.cards) == 8
    by_store = {c.store: c for c in parsed.cards}
    grocery = by_store["Grocery Store"]
    assert grocery.note == "Multiline note about grocery store\n\nwith blank line"
    assert grocery.balance == Decimal(150)
    shoes = by_store["Shoe Store"]
    assert shoes.balance == Decimal("12.50") and shoes.balance_type == "EUR"
    assert by_store["cheese"].card_id == "Käseschnitte"
    assert by_store["cheese"].barcode_encoding == "UTF-8"
    assert by_store["Pharmacy"].starred
    assert by_store["Restaurant"].barcode_value == "23456"
    assert (5, "Food") in parsed.card_groups


@pytest.mark.parametrize("name,starred", [
    ("catima_v1_starred_field.csv", True),
    ("catima_v1_invalid_starred_field.csv", False),
    ("catima_v1_no_starred_field.csv", False),
])
def test_parse_v1(name, starred):
    parsed = catima_io.parse_csv((DATA / name).read_text("utf-8"))
    assert len(parsed.cards) == 1
    assert parsed.cards[0].starred is starred


def test_import_export_roundtrip(db, tmp_path):
    zpath = tmp_path / "backup.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.write(DATA / "catima_v2.csv", "catima.csv")
        zf.writestr("card_5_front.png", b"\x89PNG fake")
    res = catima_io.import_zip(db, zpath)
    assert res.imported == 8 and res.groups == 3 and res.images == 1

    restaurant = db.list_cards(query="Restaurant")[0]
    assert db.get_card_groups(restaurant.id) == ["Food"]
    assert db.get_image(restaurant.id, "front").read_bytes() == b"\x89PNG fake"
    assert [c.store for c in db.list_cards(group="Fashion")] == ["Clothes Store", "Shoe Store"]

    # Importing again skips everything
    res2 = catima_io.import_zip(db, zpath)
    assert res2.imported == 0 and res2.skipped_duplicates == 8

    out = tmp_path / "export.zip"
    assert catima_io.export_zip(db, out) == 8
    with zipfile.ZipFile(out) as zf:
        assert f"card_{restaurant.id}_front.png" in zf.namelist()
        text = zf.read("catima.csv").decode()
    reparsed = catima_io.parse_csv(text)
    orig = {c.store: c for c in catima_io.parse_csv((DATA / "catima_v2.csv").read_text()).cards}
    for c in reparsed.cards:
        o = orig[c.store]
        for f in ("note", "valid_from", "expiry", "balance", "balance_type", "card_id",
                  "barcode_id", "barcode_type", "header_color", "star_status", "last_used"):
            assert getattr(c, f) == getattr(o, f), (c.store, f)
    assert len(reparsed.card_groups) == 5


def test_import_into_fresh_db_from_export(db, tmp_path):
    db.save_card(Card(store="A", card_id="1"))
    out = tmp_path / "e.zip"
    catima_io.export_zip(db, out)
    other = Database(tmp_path / "other")
    assert catima_io.import_zip(other, out).imported == 1


def test_search_and_sort(db):
    db.save_card(Card(store="Zeta", card_id="1"))
    db.save_card(Card(store="alpha", card_id="2"))
    s = db.save_card(Card(store="Mid", card_id="3_%"))
    db.set_starred(s, True)
    assert [c.store for c in db.list_cards()] == ["Mid", "alpha", "Zeta"]
    assert [c.store for c in db.list_cards(query="_%")] == ["Mid"]
    db.set_archived(s, True)
    assert [c.store for c in db.list_cards(archived=True)] == ["Mid"]


def test_delete_card_removes_groups_and_images(db):
    cid = db.save_card(Card(store="X", card_id="1"))
    db.set_card_groups(cid, ["G"])
    db.set_image(cid, "back", b"png")
    db.delete_card(cid)
    assert db.all_card_groups() == [] and db.get_image(cid, "back") is None


def test_color():
    v = rgb_to_argb_int(1, 0, 0)
    assert v == -65536
    assert Card(header_color=v).color_rgb() == (1.0, 0.0, 0.0)


@pytest.mark.skipif(not barcodes.available(), reason="zxing-cpp missing")
@pytest.mark.parametrize("fmt,value", [
    ("QR_CODE", "Käse 123"), ("EAN_13", "4006381333931"), ("CODE_128", "ABC-123"),
    ("AZTEC", "hello"), ("PDF_417", "hello"), ("DATA_MATRIX", "hello"), ("UPC_A", "036000291452"),
    ("EAN_8", "96385074"), ("CODE_39", "ABC123"), ("ITF", "12345678"), ("CODABAR", "A1234B"),
    ("CODE_93", "ABC123"), ("UPC_E", "01234565"),
])
def test_barcode_roundtrip(fmt, value):
    img = barcodes.render(value, fmt, scale=3)
    results = barcodes.decode(img.data, img.width, img.height)
    assert results, fmt
    assert results[0].catima_name == fmt
    assert results[0].text == value


@pytest.mark.skipif(not barcodes.available(), reason="zxing-cpp missing")
@pytest.mark.parametrize("fmt,value", [
    ("EAN_13", "not digits"), ("EAN_13", "123"), ("EAN_13", "4006381333932"),  # bad check digit
    ("EAN_8", "123"), ("UPC_A", "123"), ("UPC_E", "12"), ("ITF", "123"), ("CODABAR", "123"),
])
def test_barcode_invalid(fmt, value):
    with pytest.raises(barcodes.BarcodeError):
        barcodes.render(value, fmt)


@pytest.mark.skipif(not barcodes.available(), reason="zxing-cpp missing")
def test_check_digit_added_like_catima():
    img = barcodes.render("400638133393", "EAN_13", scale=2)
    assert barcodes.decode(img.data, img.width, img.height)[0].text == "4006381333931"


@pytest.mark.skipif(catima_io.pyzipper is None, reason="pyzipper missing")
def test_encrypted_backup(db, tmp_path):
    db.save_card(Card(store="Secret", card_id="42"))
    out = tmp_path / "enc.zip"
    catima_io.export_zip(db, out, password="hunter2")
    other = Database(tmp_path / "o")
    with pytest.raises(catima_io.PasswordRequired):
        catima_io.import_zip(other, out)
    with pytest.raises(catima_io.PasswordRequired):
        catima_io.import_zip(other, out, password="wrong")
    assert catima_io.import_zip(other, out, password="hunter2").imported == 1
