# SPDX-License-Identifier: GPL-3.0-or-later
"""Plain data model. Field names and units follow Catima so backups round-trip."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from decimal import Decimal

DEFAULT_ENCODING = "ISO-8859-1"  # Catima's default for cards


@dataclass
class Card:
    id: int | None = None
    store: str = ""
    note: str = ""
    valid_from: int | None = None  # epoch milliseconds
    expiry: int | None = None  # epoch milliseconds
    balance: Decimal = field(default_factory=lambda: Decimal(0))
    balance_type: str | None = None  # ISO 4217 code, None = points
    card_id: str = ""
    barcode_id: str | None = None  # value to encode if it differs from card_id
    barcode_type: str | None = None  # Catima/ZXing name, e.g. "QR_CODE"
    barcode_encoding: str = DEFAULT_ENCODING
    header_color: int | None = None  # signed 32-bit ARGB, as on Android
    star_status: int = 0
    last_used: int = 0  # epoch seconds
    archive_status: int = 0
    zoom_level: int = 100
    zoom_level_width: int = 100

    @property
    def barcode_value(self) -> str:
        return self.barcode_id if self.barcode_id else self.card_id

    @property
    def starred(self) -> bool:
        return bool(self.star_status)

    @property
    def archived(self) -> bool:
        return bool(self.archive_status)

    def is_expired(self, now_ms: int | None = None) -> bool:
        if self.expiry is None:
            return False
        now_ms = int(time.time() * 1000) if now_ms is None else now_ms
        return self.expiry < now_ms

    def color_rgb(self) -> tuple[float, float, float]:
        """Header colour as RGB floats; a stable colour from the name if unset."""
        if self.header_color is not None and (self.header_color & 0xFF000000):
            argb = self.header_color & 0xFFFFFFFF
            return (((argb >> 16) & 0xFF) / 255, ((argb >> 8) & 0xFF) / 255, (argb & 0xFF) / 255)
        return generated_color(self.store)


PALETTE = [
    (0.21, 0.52, 0.89), (0.15, 0.64, 0.41), (0.90, 0.38, 0.0), (0.75, 0.11, 0.16),
    (0.57, 0.25, 0.67), (0.39, 0.27, 0.18), (0.0, 0.55, 0.6), (0.85, 0.2, 0.55),
]


def generated_color(name: str) -> tuple[float, float, float]:
    h = 0
    for ch in name:
        h = (h * 31 + ord(ch)) & 0xFFFFFFFF
    return PALETTE[h % len(PALETTE)]


def rgb_to_argb_int(r: float, g: float, b: float) -> int:
    v = 0xFF000000 | (round(r * 255) << 16) | (round(g * 255) << 8) | round(b * 255)
    return v - (1 << 32) if v >= (1 << 31) else v  # Java int


IMAGE_KINDS = ("front", "back", "icon")
