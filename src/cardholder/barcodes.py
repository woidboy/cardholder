# SPDX-License-Identifier: GPL-3.0-or-later
"""Barcode rendering and decoding with zxing-cpp (>= 3.0)."""

from __future__ import annotations

from dataclasses import dataclass
from gettext import gettext as _

try:
    import zxingcpp
except ImportError:  # the UI degrades gracefully without it
    zxingcpp = None

# Catima stores ZXing (Java) enum names; map them to zxing-cpp format names.
FORMATS: dict[str, tuple[str, str, bool]] = {
    # catima name: (zxing-cpp attribute, label, is 2D)
    "AZTEC": ("Aztec", "Aztec", True),
    "CODABAR": ("Codabar", "Codabar", False),
    "CODE_39": ("Code39", "Code 39", False),
    "CODE_93": ("Code93", "Code 93", False),
    "CODE_128": ("Code128", "Code 128", False),
    "DATA_MATRIX": ("DataMatrix", "Data Matrix", True),
    "EAN_8": ("EAN8", "EAN-8", False),
    "EAN_13": ("EAN13", "EAN-13", False),
    "ITF": ("ITF", "ITF", False),
    "PDF_417": ("PDF417", "PDF 417", False),
    "QR_CODE": ("QRCode", "QR Code", True),
    "UPC_A": ("UPCA", "UPC-A", False),
    "UPC_E": ("UPCE", "UPC-E", False),
}
CATIMA_NAMES = list(FORMATS)
_NUMERIC_LENGTHS = {"EAN_13": (12, 13), "EAN_8": (7, 8), "UPC_A": (11, 12), "UPC_E": (7, 8)}
_FROM_ZX = {v[0]: k for k, v in FORMATS.items()}


def available() -> bool:
    return zxingcpp is not None


def label(catima_name: str | None) -> str:
    if not catima_name:
        return _("No barcode")
    return FORMATS.get(catima_name, (None, catima_name, False))[1]


def is_2d(catima_name: str | None) -> bool:
    return bool(catima_name) and FORMATS.get(catima_name, (None, None, False))[2]


@dataclass
class GrayImage:
    width: int
    height: int
    data: bytes  # 8-bit luminance, rows tightly packed


class BarcodeError(Exception):
    pass


def render(value: str, catima_name: str, encoding: str = "ISO-8859-1", scale: int = 1) -> GrayImage:
    """Render a barcode at module size `scale`. Raises BarcodeError for invalid input."""
    if zxingcpp is None:
        raise BarcodeError(_("Barcode support (zxing-cpp) is not installed"))
    if catima_name not in FORMATS:
        raise BarcodeError(_("Unsupported barcode type"))
    if not value:
        raise BarcodeError(_("Nothing to encode"))
    # zxing-cpp silently zero-pads short numeric codes, which would show a *different*
    # number at the till. Enforce the lengths Java ZXing (and so Catima) accepts;
    # the shorter length gets its check digit computed, the longer one is verified.
    lengths = _NUMERIC_LENGTHS.get(catima_name)
    if lengths and (not value.isdigit() or not value.isascii() or len(value) not in lengths):
        raise BarcodeError(_("{type} needs {a} or {b} digits").format(
            type=label(catima_name), a=lengths[0], b=lengths[1]))
    if catima_name == "ITF" and (not value.isdigit() or len(value) % 2):
        raise BarcodeError(_("ITF needs an even number of digits"))
    fmt = getattr(zxingcpp.BarcodeFormat, FORMATS[catima_name][0])
    content: str | bytes = value
    if not value.isascii() and (is_2d(catima_name) or catima_name == "PDF_417"):
        # Honour the card's charset for byte-mode symbologies, like Catima does.
        try:
            content = value.encode(encoding)
        except (LookupError, UnicodeEncodeError):
            content = value.encode("utf-8")
    try:
        bc = zxingcpp.create_barcode(content, fmt)
        img = bc.to_image(scale=scale, add_hrt=False, add_quiet_zones=True)
    except Exception as e:  # zxing raises ValueError/RuntimeError for bad content
        raise BarcodeError(_("This value can't be encoded as {type}").format(type=label(catima_name))) from e
    mv = memoryview(img)
    h, w = mv.shape
    return GrayImage(w, h, mv.tobytes())


@dataclass
class ScanResult:
    text: str
    catima_name: str | None


def decode(buffer: bytes, width: int, height: int, fmt: str = "Lum", row_stride: int = 0) -> list[ScanResult]:
    """Decode barcodes from a raw image. fmt is a zxingcpp.ImageFormat name (Lum, RGB, RGBA...)."""
    if zxingcpp is None:
        return []
    buffer = bytes(buffer)  # ImageView doesn't own the data: keep a reference alive here
    view = zxingcpp.ImageView(buffer, width, height, getattr(zxingcpp.ImageFormat, fmt), row_stride)
    out = []
    for r in zxingcpp.read_barcodes(view):
        if r.valid and r.text:
            out.append(_normalise(r))
    return out


def _normalise(r) -> ScanResult:
    """Match Java ZXing (what Catima uses): UPC-A as 12 digits, UPC-E as 8 digits."""
    name = _FROM_ZX.get(r.format.name)
    text = r.text
    extra = r.extra or {}
    if name == "UPC_E" and isinstance(extra, dict) and extra.get("UPCE"):
        text = extra["UPCE"]
    elif name in ("EAN_13", "UPC_A") and len(text) == 13 and text.startswith("0"):
        name, text = "UPC_A", text[1:]
    return ScanResult(text, name)
