"""What counts as one emoji, for an entry type's `emoji` field.

No emoji library is a dependency, so this reads the sequence the way the Unicode emoji rules build one: a picture, then any
variation selector, skin tone or tag characters, joined to more pictures by a zero-width joiner; a flag is two regional
indicators; a keycap is a digit, `#` or `*`, an optional variation selector and U+20E3. The pictures are matched by block,
not one by one, so a few symbols that are not emoji pass; text, digits and punctuation never do.
"""

ZWJ = 0x200D
VARIATION_SELECTOR_16 = 0xFE0F
KEYCAP = 0x20E3
KEYCAP_BASES = frozenset(map(ord, "0123456789#*"))

# Single code points outside the big blocks that are emoji (©, ®, ‼, ™, arrows, clocks, squares and so on).
_BMP_SINGLES = frozenset({0xA9, 0xAE, 0x203C, 0x2049, 0x2122, 0x2139, 0x24C2, 0x25B6, 0x25C0, 0x2B50, 0x2B55, 0x3030, 0x303D, 0x3297, 0x3299})
_BMP_RANGES = (
    (0x2194, 0x2199),
    (0x21A9, 0x21AA),
    (0x231A, 0x231B),
    (0x2328, 0x2328),
    (0x23CF, 0x23CF),
    (0x23E9, 0x23F3),
    (0x23F8, 0x23FA),
    (0x25AA, 0x25AB),
    (0x25FB, 0x25FE),
    (0x2600, 0x27BF),  # miscellaneous symbols and dingbats
    (0x2934, 0x2935),
    (0x2B05, 0x2B07),
    (0x2B1B, 0x2B1C),
)
_PICTURES = (0x1F000, 0x1FAFF)  # mahjong and cards through the extended pictographs, flags and skin tones handled apart
_REGIONAL = (0x1F1E6, 0x1F1FF)
_SKIN_TONES = (0x1F3FB, 0x1F3FF)
_TAGS = (0xE0020, 0xE007F)

MAX_CODE_POINTS = 24  # the longest sequences (a family or a couple with skin tones) are about a dozen


def _within(cp: int, bounds: tuple[int, int]) -> bool:
    return bounds[0] <= cp <= bounds[1]


def _is_regional(cp: int) -> bool:
    return _within(cp, _REGIONAL)


def _is_picture(cp: int) -> bool:
    if cp in _BMP_SINGLES or any(_within(cp, r) for r in _BMP_RANGES):
        return True
    return _within(cp, _PICTURES) and not _is_regional(cp) and not _within(cp, _SKIN_TONES)


def _is_trailer(cp: int) -> bool:
    """A code point that stays with the picture before it."""
    return cp == VARIATION_SELECTOR_16 or _within(cp, _SKIN_TONES) or _within(cp, _TAGS)


def emoji_count(text: str) -> int | None:
    """How many emoji `text` holds, or None when anything in it is not part of an emoji (a letter, a digit on its own, a space)."""
    cps = [ord(c) for c in text]
    n, i, count = len(cps), 0, 0
    while i < n:
        cp = cps[i]
        if _is_regional(cp):
            if i + 1 >= n or not _is_regional(cps[i + 1]):
                return None  # one regional indicator alone is not a flag
            i += 2
        elif cp in KEYCAP_BASES:
            i += 1
            if i < n and cps[i] == VARIATION_SELECTOR_16:
                i += 1
            if i >= n or cps[i] != KEYCAP:
                return None
            i += 1
        elif _is_picture(cp):
            i += 1
            while True:
                while i < n and _is_trailer(cps[i]):
                    i += 1
                if i + 1 < n and cps[i] == ZWJ and _is_picture(cps[i + 1]):
                    i += 2  # a joined picture is part of the same emoji
                    continue
                break
        else:
            return None
        count += 1
    return count


def is_one_emoji(text: str) -> bool:
    """Whether `text` is exactly one emoji and nothing else (no spaces around it)."""
    return 0 < len(text) <= MAX_CODE_POINTS and emoji_count(text) == 1
