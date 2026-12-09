"""Modes of a variant (§1.1, §2.1): full translation or summary at a level, and what
follows from them: the variant id, the lexicon (§7.1), the factor of the languages (§15.2)."""

import json
from functools import lru_cache

from .constants import (CJK_LANGUAGES, DEFAULT_SUMMARY_LEVEL, SUMMARY_LEVELS,
                        SUMMARY_TOLERANCE, SUMMARY_TOLERANCE_CJK, skill_dir)

MODES = ("full", "summary")


def base(code):
    """Main subtag of a language code, lower case (pt-BR → pt)."""
    return (code or "").split("-")[0].lower()


def same_language(a, b):
    return base(a) == base(b)


def variant_id(mode, level, lang):
    """full-<lang>, or summary-<level>-<lang> (§2.1)."""
    if mode == "summary":
        return f"summary-{level or DEFAULT_SUMMARY_LEVEL}-{lang}"
    return f"full-{lang}"


def needs_lexicon(var_state, source_lang):
    """No lexicon in a summary in the language of the source; otherwise one (§7.1)."""
    return not (var_state.get("mode") == "summary"
                and same_language(var_state.get("lang"), source_lang))


def describe(var_state):
    """The mode in words, for prompts and messages: "full translation", "summary at the
    extended level"."""
    if var_state.get("mode") == "summary":
        return f"summary at the {var_state.get('level') or DEFAULT_SUMMARY_LEVEL} level"
    return "full translation"


@lru_cache(maxsize=None)
def _factors():
    data = json.loads((skill_dir() / "data" / "language-factors.json")
                      .read_text(encoding="utf-8"))
    return data["factors"], data["other"]


def factor(code):
    factors, other = _factors()
    return factors.get(base(code), other)


def pair_factor(source_lang, lang):
    """f(result) / f(source), 1 in the same language (§9.2, §15.2)."""
    if same_language(source_lang, lang):
        return 1.0
    return factor(lang) / factor(source_lang)


def level_tolerance(source_lang, lang):
    """±15 points, ±25 when only one of the two languages is Chinese, Japanese or Korean
    (§9.2): their ratios are not reciprocal."""
    cjk = [base(c) in CJK_LANGUAGES for c in (source_lang, lang)]
    return SUMMARY_TOLERANCE_CJK if cjk[0] != cjk[1] else SUMMARY_TOLERANCE


def level_share(level):
    return SUMMARY_LEVELS[level]

