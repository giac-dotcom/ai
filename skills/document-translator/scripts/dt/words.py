"""Word count of the scripts (§5.7): whitespace-separated words, except that every
character of a script without spaces (zh, ja, th) counts as one word."""

from .constants import NO_SPACE_RANGES


def _no_space(ch: str) -> bool:
    cp = ord(ch)
    for lo, hi in NO_SPACE_RANGES:
        if lo <= cp <= hi:
            return True
    return False


def count_words(text: str) -> int:
    total = 0
    for token in text.split():
        rest = []
        for ch in token:
            if _no_space(ch):
                total += 1
                rest.append(" ")
            else:
                rest.append(ch)
        total += len("".join(rest).split())
    return total
