"""The autonomous execution (§3.12): the choices made in place of the user.

Autonomy holds only for the invocation that asks for it: it is a datum of the session
(`status --auto`, overwritten by every status, §4.3), read by the other commands for their
next: lines, and removed by the messages that end an autonomous request (end-step, generate);
after a stop the agent answers the user's next message with a status without --auto. What
stays is the log of the choices, in the state of the variant (§4.4): end-step and generate
print the ones not reported yet, once.
"""

AUTO_NOTE = "autonomous run (status --auto)"

# §3.12, §10.7: a format that cannot be produced stops the run before the execution
AUTO_NOT_PRODUCIBLE = (
    "in this autonomous run (status --auto) stop before the execution, without choosing "
    "another format yourself: tell the user in one message that the PDF cannot be produced "
    "(the reason: lines, translated), that DOCX, then HTML, can be produced instead, and "
    "that nothing was processed; end with the generic line of every question and stop "
    "(no confirm-plan)")


def active(root_state):
    """status --auto in this session."""
    return bool((root_state.get("session") or {}).get("auto"))


def end(wf):
    """The autonomous invocation is over: a later request in this conversation is not
    autonomous unless the user asks again (§3.12)."""
    root = wf.load_state()
    session = root.get("session") or {}
    if session.pop("auto", None) is not None:
        wf.save_state(root)


def record(st, key, text, chapters=None):
    """A choice made in place of the user, in the state of the variant (not saved here).
    A choice with the same key not reported yet is replaced, so a command run again (or a
    status after a compaction) does not report it twice."""
    pending = st.setdefault("auto_choices", [])
    entry = {"key": key, "text": text}
    if chapters is not None:
        entry["chapters"] = list(chapters)
    for i, old in enumerate(pending):
        if old["key"] == key:
            pending[i] = entry
            return entry
    pending.append(entry)
    return entry


def pending_chapters(st, key):
    for old in st.get("auto_choices") or []:
        if old["key"] == key:
            return old.get("chapters") or []
    return []


def take_root_pending(root, st):
    """Choices recorded in the root before the variant existed (status --rebuilt), moved
    into the variant. Returns True when the root changed."""
    session = root.get("session") or {}
    moved = session.pop("auto_pending", None)
    for entry in moved or []:
        record(st, entry["key"], entry["text"])
    return moved is not None


def report(st):
    """The choices not reported yet, moved to auto_reported (each is reported once)."""
    pending = st.pop("auto_choices", None) or []
    if pending:
        st.setdefault("auto_reported", []).extend(pending)
    return [e["text"] for e in pending]
