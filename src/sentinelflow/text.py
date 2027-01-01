"""Comparing text that people type in Turkish or without Turkish letters."""

from __future__ import annotations

import unicodedata


def fold_case(value: str) -> str:
    """Comparable form of a text without case, with one kind of i.

    ``str.lower`` is not enough: "GİZLİ" becomes "gi̇zli̇" (with a combining dot),
    which does not contain "gizli", and "YILDIRIM" becomes "yildirim", which is
    not "yıldırım".
    """
    folded = unicodedata.normalize("NFC", value).casefold()
    return folded.replace("i\u0307", "i").replace("ı", "i")


def fold_text(value: str) -> str:
    """Like ``fold_case`` and also without accents: "Şükrü" and "SUKRU" are equal.

    Different words can become equal too: "açılış" then contains "acil".
    """
    decomposed = unicodedata.normalize("NFKD", fold_case(value))
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))
