from __future__ import annotations

import base64

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhWMjWwAAAABJRU5ErkJggg==")
PNG_SIGNATURE = PNG[:8]


def unique_png(label: str) -> bytes:
    return PNG + label.encode("ascii")


def small_pdf(label: str) -> bytes:
    return b"%PDF-1.4\n" + label.encode("ascii") + b"\n%%EOF\n"
