"""Catching prohibited goods in a listing.

A product is checked when it is created and when it is edited. The check looks
at its name, its declared category and its description, and compares them with
the seeded keyword list after normalising the Arabic: hamza forms, taa marbuta,
diacritics, tatweel and case are folded first, so «أسلحة» and «اسلحه» are the
same word.

Matching is a substring test for Arabic and a word-boundary test for Latin, so
«رصاص حي» is caught but a pencil is not.
"""

import re

from django.core.exceptions import ValidationError

#: harakat, tatweel and the Quranic marks nobody types on purpose
_ARABIC_NOISE = re.compile(r"[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed\u0640]")
_FOLD = str.maketrans(
    {
        "أ": "ا",
        "إ": "ا",
        "آ": "ا",
        "ٱ": "ا",
        "ى": "ي",
        "ة": "ه",
        "ؤ": "و",
        "ئ": "ي",
        "ﻻ": "لا",
    }
)
_SPACES = re.compile(r"\s+")
_LATIN = re.compile(r"^[a-z0-9 ]+$")


def normalize_text(value: str) -> str:
    """Fold a string so two spellings of the same word compare equal."""
    if not value:
        return ""
    text = _ARABIC_NOISE.sub("", str(value)).translate(_FOLD).lower()
    return _SPACES.sub(" ", text).strip()


def _term_in(blob: str, term: str) -> bool:
    if not term:
        return False
    if _LATIN.match(term):
        pattern = r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])"
        return re.search(pattern, blob) is not None
    # Arabic: a substring is enough, but short fragments would fire on everything
    return len(term) >= 3 and term in blob


def find_violation(*texts):
    """The first prohibited keyword or category name that appears in `texts`."""
    from .models import ProhibitedCategory, ProhibitedKeyword

    blob = normalize_text(" ".join(str(t) for t in texts if t))
    if not blob:
        return None

    keywords = ProhibitedKeyword.objects.filter(
        is_active=True, category__is_active=True
    ).select_related("category")
    for keyword in keywords:
        if _term_in(blob, keyword.term_normalized or normalize_text(keyword.term)):
            return keyword

    for category in ProhibitedCategory.objects.filter(is_active=True):
        for name in (category.name_ar, category.name):
            if _term_in(blob, normalize_text(name)):
                return category
    return None


def violation_message(violation) -> str:
    """The Arabic message a seller sees when a listing is refused."""
    if violation is None:
        return ""
    category = getattr(violation, "category", violation)
    return (
        f"لا يمكن نشر هذا المنتج: يبدو أنه من قسم «{category.name_ar}» "
        "وهو ممنوع على سوق. راجع سياسة المنتجات الممنوعة."
    )


def check_product(name, category="", description="") -> None:
    """Raise a 400-shaped error when the listing looks prohibited."""
    violation = find_violation(name, category, description)
    if violation is not None:
        raise ValidationError({"prohibited": [violation_message(violation)]})
