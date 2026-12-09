"""The lock files of the root and of a variant (§4.6): a date and time, no session identity.

A lock updated less than LOCK_VALID_SECONDS ago is recent and stops whoever would take it
(unless --takeover); an older one is abandoned and ignored. The age comes from the time
written in the file; a lock whose time cannot be read counts as abandoned.
"""

from datetime import datetime, timezone

from .constants import LOCK_VALID_SECONDS
from .store import write_text_atomic


def _now():
    return datetime.now(timezone.utc)


def write(path):
    """Take or update the lock: the current time, atomically (§4.5)."""
    write_text_atomic(path, _now().isoformat(timespec="seconds") + "\n")


def age(path):
    """Seconds since the lock was updated; None without a lock, inf when unreadable."""
    try:
        text = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    except OSError:
        return float("inf")
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        return float("inf")
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (_now() - when).total_seconds())


def recent(path):
    a = age(path)
    return a is not None and a < LOCK_VALID_SECONDS


def release(path):
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def age_text(seconds):
    """'2 min ago', 'less than a minute ago', '3 h ago', 'unreadable'."""
    if seconds == float("inf"):
        return "time unreadable"
    minutes = int(seconds // 60)
    if minutes < 1:
        return "less than a minute ago"
    if minutes < 120:
        return f"{minutes} min ago"
    return f"{minutes // 60} h ago"


def describe(path):
    """The age and whether the lock still holds, for status (§3.3 point 3)."""
    a = age(path)
    if a is None:
        return "removed meanwhile"
    state = "recent" if a < LOCK_VALID_SECONDS else "abandoned, ignored"
    return f"updated {age_text(a)} ({state})"


TAKEOVER = ("if this conversation was already working on this document (for example after "
            "a compaction of the context), run the same command again with --takeover; "
            "otherwise tell the user in one message that another conversation is working on "
            "this document and stop")


def stop_reason(what, path):
    return (f"{what} is locked by a conversation working on this document: the lock was "
            f"updated {age_text(age(path))} (a lock is valid for "
            f"{LOCK_VALID_SECONDS // 60} minutes)")
