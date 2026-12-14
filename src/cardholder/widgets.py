# SPDX-License-Identifier: GPL-3.0-or-later
"""Custom widgets: the card face (colour band + crisp barcode) and list badge."""

from __future__ import annotations

import math
from gettext import gettext as _

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("PangoCairo", "1.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango, PangoCairo  # noqa: E402

from . import barcodes  # noqa: E402
from .models import Card  # noqa: E402

_INVERT = bytes(255 - i for i in range(256))


def _rounded(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def _is_light(rgb) -> bool:
    r, g, b = rgb
    return 0.299 * r + 0.587 * g + 0.114 * b > 0.6


def barcode_mask(img: barcodes.GrayImage) -> cairo.ImageSurface:
    """A8 surface where bars are opaque. Used as a mask so scaling stays crisp."""
    stride = cairo.ImageSurface.format_stride_for_width(cairo.FORMAT_A8, img.width)
    inv = img.data.translate(_INVERT)
    if stride != img.width:
        pad = bytes(stride - img.width)
        inv = b"".join(inv[y * img.width:(y + 1) * img.width] + pad for y in range(img.height))
    return cairo.ImageSurface.create_for_data(bytearray(inv), cairo.FORMAT_A8, img.width, img.height, stride)


class CardFace(Gtk.DrawingArea):
    """Catima-style card: coloured header with the store name, white body with the barcode."""

    def __init__(self, fullscreen: bool = False):
        super().__init__()
        self.fullscreen = fullscreen
        self.card: Card | None = None
        self._mask: cairo.ImageSurface | None = None
        self.error: str | None = None
        self.set_draw_func(self._draw)
        self.set_hexpand(True)
        if fullscreen:
            self.set_vexpand(True)
        self.update_property([Gtk.AccessibleProperty.LABEL], [_("Barcode")])

    def set_card(self, card: Card | None):
        self.card = card
        self._mask = None
        self.error = None
        if card and card.barcode_type:
            try:
                self._mask = barcode_mask(barcodes.render(
                    card.barcode_value, card.barcode_type, card.barcode_encoding))
            except barcodes.BarcodeError as e:
                self.error = str(e)
        if not self.fullscreen:
            two_d = barcodes.is_2d(card.barcode_type) if card else False
            self.set_content_height(330 if two_d else 230 if card and card.barcode_type else 170)
        self.queue_draw()

    def _draw(self, _area, cr, width, height):
        card = self.card
        if card is None:
            return
        band = 0 if self.fullscreen else 52
        radius = 0 if self.fullscreen else 14
        color = card.color_rgb()

        if not self.fullscreen:
            _rounded(cr, 0, 0, width, height, radius)
            cr.set_source_rgb(*color)
            cr.fill()
            # store name in the band
            layout = PangoCairo.create_layout(cr)
            layout.set_text(card.store, -1)
            layout.set_font_description(Pango.FontDescription.from_string("Sans Bold 15"))
            layout.set_width((width - 32) * Pango.SCALE)
            layout.set_ellipsize(Pango.EllipsizeMode.END)
            _w, th = layout.get_pixel_size()
            cr.move_to(16, (band - th) / 2)
            cr.set_source_rgb(*((0.1, 0.1, 0.1) if _is_light(color) else (1, 1, 1)))
            PangoCairo.show_layout(cr, layout)

        # white body
        inset = 0 if self.fullscreen else 6
        bx, by, bw, bh = inset, band, width - 2 * inset, height - band - inset
        _rounded(cr, bx, by, bw, bh, max(radius - inset, 1))
        cr.set_source_rgb(1, 1, 1)
        cr.fill()

        # card id text at the bottom
        id_h = 0
        if card.card_id:
            layout = PangoCairo.create_layout(cr)
            layout.set_text(card.card_id, -1)
            size = 16 if self.fullscreen else 13
            layout.set_font_description(Pango.FontDescription.from_string(f"Monospace {size}"))
            layout.set_width((bw - 24) * Pango.SCALE)
            layout.set_alignment(Pango.Alignment.CENTER)
            layout.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            _w, id_h = layout.get_pixel_size()
            big = self._mask is None
            if big:  # no barcode: show the number large and centred
                layout.set_font_description(Pango.FontDescription.from_string("Monospace Bold 22"))
                _w, id_h = layout.get_pixel_size()
                cr.move_to(bx + 12, by + (bh - id_h) / 2)
            else:
                cr.move_to(bx + 12, by + bh - id_h - 10)
            cr.set_source_rgb(0.1, 0.1, 0.1)
            PangoCairo.show_layout(cr, layout)
            id_h += 14

        if self._mask is not None:
            pad = 10
            aw, ah = bw - 2 * pad, bh - 2 * pad - id_h
            mw, mh = self._mask.get_width(), self._mask.get_height()
            if not barcodes.is_2d(card.barcode_type) and card.barcode_type != "PDF_417":
                # Linear codes: integral module width, bars as tall as fits (max half the width)
                sx = aw / mw
                if sx >= 2:
                    sx = math.floor(sx)
                sy = min(ah, mw * sx * 0.5) / mh
            else:
                s = min(aw / mw, ah / mh)
                if s >= 2:
                    s = math.floor(s)
                sx = sy = s
            dw, dh = mw * sx, mh * sy
            x = bx + pad + (aw - dw) / 2
            y = by + pad + (ah - dh) / 2
            cr.save()
            cr.translate(x, y)
            cr.scale(sx, sy)
            pattern = cairo.SurfacePattern(self._mask)
            pattern.set_filter(cairo.FILTER_NEAREST)
            cr.set_source_rgb(0, 0, 0)
            cr.mask(pattern)
            cr.restore()
        elif self.error:
            layout = PangoCairo.create_layout(cr)
            layout.set_text(self.error, -1)
            layout.set_width((bw - 24) * Pango.SCALE)
            layout.set_alignment(Pango.Alignment.CENTER)
            layout.set_wrap(Pango.WrapMode.WORD_CHAR)
            _w, th = layout.get_pixel_size()
            cr.move_to(bx + 12, by + 16)
            cr.set_source_rgb(0.75, 0.11, 0.16)
            PangoCairo.show_layout(cr, layout)


class CardBadge(Gtk.DrawingArea):
    """Round badge: the card's icon image, or its initial on the card colour."""

    def __init__(self, card: Card, icon_path=None, size: int = 40):
        super().__init__()
        self.card = card
        self.size = size
        self._pixbuf = None
        if icon_path:
            try:
                self._pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(icon_path), size * 2, size * 2, True)
            except GLib.Error:
                pass
        self.set_content_width(size)
        self.set_content_height(size)
        self.set_valign(Gtk.Align.CENTER)
        self.set_draw_func(self._draw)

    def _draw(self, _a, cr, w, h):
        r = min(w, h) / 2
        cr.arc(w / 2, h / 2, r, 0, 2 * math.pi)
        cr.clip()
        if self._pixbuf is not None:
            pw, ph = self._pixbuf.get_width(), self._pixbuf.get_height()
            s = max(w / pw, h / ph)
            cr.translate((w - pw * s) / 2, (h - ph * s) / 2)
            cr.scale(s, s)
            Gdk.cairo_set_source_pixbuf(cr, self._pixbuf, 0, 0)
            cr.paint()
            return
        color = self.card.color_rgb()
        cr.set_source_rgb(*color)
        cr.paint()
        initial = (self.card.store.strip()[:1] or "?").upper()
        layout = PangoCairo.create_layout(cr)
        layout.set_text(initial, -1)
        layout.set_font_description(Pango.FontDescription.from_string(f"Sans Bold {int(self.size * 0.4)}px"))
        tw, th = layout.get_pixel_size()
        cr.move_to((w - tw) / 2, (h - th) / 2)
        cr.set_source_rgb(*((0.1, 0.1, 0.1) if _is_light(color) else (1, 1, 1)))
        PangoCairo.show_layout(cr, layout)


def load_image_as_png(path: str, max_size: int = 1600) -> bytes:
    """Load any image GdkPixbuf understands, apply EXIF rotation, downscale, return PNG bytes."""
    pb = GdkPixbuf.Pixbuf.new_from_file(path)
    pb = pb.apply_embedded_orientation() or pb
    w, h = pb.get_width(), pb.get_height()
    s = min(1.0, max_size / max(w, h))
    if s < 1:
        pb = pb.scale_simple(max(1, int(w * s)), max(1, int(h * s)), GdkPixbuf.InterpType.BILINEAR)
    ok, data = pb.save_to_bufferv("png", [], [])
    return bytes(data)


def scan_image_file(path: str) -> list[barcodes.ScanResult]:
    """Find barcodes in an image file (photo or screenshot)."""
    pb = GdkPixbuf.Pixbuf.new_from_file(path)
    pb = pb.apply_embedded_orientation() or pb
    if max(pb.get_width(), pb.get_height()) > 2400:
        s = 2400 / max(pb.get_width(), pb.get_height())
        pb = pb.scale_simple(int(pb.get_width() * s), int(pb.get_height() * s), GdkPixbuf.InterpType.BILINEAR)
    fmt = "RGBA" if pb.get_has_alpha() else "RGB"
    return barcodes.decode(pb.get_pixels(), pb.get_width(), pb.get_height(), fmt, pb.get_rowstride())


def format_date(ms: int | None) -> str:
    if ms is None:
        return ""
    dt = GLib.DateTime.new_from_unix_local(ms // 1000)
    return dt.format("%x") if dt else ""


def format_balance(card: Card) -> str:
    amount = card.balance
    if card.balance_type:
        q = amount.quantize(1) if amount == amount.to_integral() else amount
        return f"{q} {card.balance_type}"
    n = amount.normalize()
    return _("{n} points").format(n=format(n, "f"))
