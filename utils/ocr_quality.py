"""Deterministic OCR source-text anomaly checks.

These rules are independent of any OCR model: they only inspect recognized
text for patterns that are rare in normal Japanese/Chinese manga lettering
but common in OCR misreads.  They are low-cost triage hints stored on the
``ocr_low_conf`` program tag (reason codes), never automatic text edits.
"""

from __future__ import annotations

import re

LEADING_LONG_VOWEL = "leading_long_vowel"
LONG_VOWEL_MIDDLE_DOT = "long_vowel_middle_dot"
REPEATED_MIDDLE_DOTS = "repeated_middle_dots"
MIXED_ELLIPSIS = "mixed_ellipsis"
FULLSIZE_COMBINING_KANA = "fullsize_combining_kana"

REASON_DESCRIPTIONS = {
    LEADING_LONG_VOWEL: "line starts with an isolated katakana long-vowel mark",
    LONG_VOWEL_MIDDLE_DOT: "long-vowel mark next to a middle dot",
    REPEATED_MIDDLE_DOTS: "three or more consecutive middle dots",
    MIXED_ELLIPSIS: "middle dots mixed with ellipsis marks",
    FULLSIZE_COMBINING_KANA: "full-size kana where a small combining kana is expected",
}

# Opening brackets/quotes are ignored when checking a line-leading long vowel
# (e.g. 「ー...」 is still suspicious).
_LEADING_OPENERS = re.compile(r"^[「『（(【\[\s]+")
_MIDDLE_DOTS = "・·･"
# Compound kana are written with a small ゃ/ゅ/ょ. OCR of hand-lettered text
# often emits the full-size form instead (じゃ → じや). に/ひ are left out:
# にやにや and ひや (chill) are legitimate full-size spellings.
_IROHA_BASES = "きしちみりぎじぢびぴウクシチミリギジヂビピツフ"
_YAYUYO = "やゆよヤユヨ"
_FULLSIZE_COMPOUND = re.compile("(?<=[" + _IROHA_BASES + "])[" + _YAYUYO + "]")


def detect_ocr_text_anomalies(text: object) -> list[str]:
    """Return stable reason codes for suspicious OCR source text."""
    raw = str(text or "")
    if not raw.strip():
        return []
    reasons: list[str] = []
    seen: set[str] = set()

    def add(code: str) -> None:
        if code not in seen:
            seen.add(code)
            reasons.append(code)

    for raw_line in raw.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw_line.strip()
        if not line:
            continue
        head = _LEADING_OPENERS.sub("", line, count=1)
        if head.startswith("ー"):
            add(LEADING_LONG_VOWEL)
        if re.search(r"ー[" + _MIDDLE_DOTS + r"]|[" + _MIDDLE_DOTS + r"]ー", line):
            add(LONG_VOWEL_MIDDLE_DOT)
        if re.search(r"[" + _MIDDLE_DOTS + r"]{3,}", line):
            add(REPEATED_MIDDLE_DOTS)
        if re.search(
            r"[" + _MIDDLE_DOTS + r"]+[…]+|[…]+[" + _MIDDLE_DOTS + r"]+", line
        ):
            add(MIXED_ELLIPSIS)
        if _FULLSIZE_COMPOUND.search(line):
            add(FULLSIZE_COMBINING_KANA)
    return reasons
