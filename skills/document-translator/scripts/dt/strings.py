"""Phrases of the result document (§3.9): English base text filled in by confirm-split,
translated by the main thread into strings.draft.json, checked by confirm-plan."""

from . import languages
from .constants import STRING_KEYS
from .modes import same_language


def english(metadata, source_lang, lang, date, mode="full", level=None):
    """The phrases in English, filled in with the data of the document and of the variant
    (§3.9). The notice names mode, level, languages, original title, author and date."""
    title = metadata.get("title", "")
    author = metadata.get("author", "")
    by = f" ({author})" if author else ""
    src, res = languages.name(source_lang), languages.name(lang)
    if mode == "summary":
        if same_language(source_lang, lang):
            notice = (f"Automatic summary (level {level}) of the {src} original {title}{by}, "
                      f"generated on {date} and not reviewed.")
            warning = ("This chapter could not be summarized automatically and is "
                       "reproduced in full.")
        else:
            notice = (f"Automatic summary (level {level}) in {res} of the {src} original "
                      f"{title}{by}, generated on {date} and not reviewed.")
            warning = (f"This chapter could not be summarized automatically in {res} and is "
                       f"reproduced in full in the original {src}.")
    else:
        notice = (f"Automatic translation from {src} of {title}{by}, "
                  f"generated on {date} and not reviewed.")
        warning = (f"This chapter could not be translated automatically into {res} and is "
                   f"reproduced in the original {src}.")
    return {
        "notice": notice,
        "source_language_warning": warning,
        "admonition.note": "Note",
        "admonition.tip": "Tip",
        "admonition.warning": "Warning",
        "admonition.important": "Important",
        "admonition.caution": "Caution",
        "toc_title": "Table of Contents",
        "title": title,
    }


def check_draft(draft, metadata, date):
    """Errors of a strings.draft.json (§3.9 point 3); empty when it is valid."""
    if not isinstance(draft, dict):
        return ["the draft must be one JSON object with the keys of the phrases"]
    errors = []
    for key in STRING_KEYS:
        value = draft.get(key)
        if not isinstance(value, str) or not value.strip():
            errors.append(f"missing or empty key: {key}")
    for key in draft:
        if key not in STRING_KEYS:
            errors.append(f"unknown key: {key}")
    notice = draft.get("notice") if isinstance(draft.get("notice"), str) else ""
    if notice:
        literal = {"original title": metadata.get("title", ""),
                   "author": metadata.get("author", ""), "date": date}
        for what, value in literal.items():
            if value and value not in notice:
                errors.append(f"the notice must contain the {what} exactly as written: {value}")
    return errors
