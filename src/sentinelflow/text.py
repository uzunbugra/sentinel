"""Comparing text that people type in Turkish or without Turkish letters."""

from __future__ import annotations

import unicodedata


def fold_text(value: str) -> str:
    """Comparable form of a text: no case, no accents, one kind of i.

    ``str.lower`` is not enough: "GİZLİ" becomes "gi̇zli̇" (with a combining dot),
    which does not contain "gizli", and "YILDIRIM" becomes "yildirim", which is
    not "yıldırım".
    """
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return plain.replace("ı", "i")
